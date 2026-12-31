"""Offline web update protocol tests, plus the shipped updater in a file-only checkout."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import test_team_update as fixture
from team_portal import client_update as cu, device_round as dr, sync_client as sc

JOB = 'a' * 32
NEXT = dr.VERSION.rsplit('.', 1)[0] + '.' + str(int(dr.VERSION.rsplit('.', 1)[1]) + 1)
PLATFORM = 'Windows' if (fixture.ROOT / 'ops/windows/team_update.ps1').exists() else 'macOS'


class WebUpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        raw = base / 'spaces/me/raw'
        (raw / 'ai').mkdir(parents=True)
        self.p = dict(user_id='member', device='dev_123', expected_instance='example',
                      token='not-a-real-token', state_dir=str(base / 'state'), _bound_archive=True,
                      url='https://team.bitflows.cn', sources=['ai'], roots={'raw': str(raw)})
        Path(self.p['state_dir']).mkdir()
        isolated = patch.dict(os.environ, {'AGENTOS_STATE_DIR': str(base / 'private'),
                                          'CODEX_HOME': str(base / 'codex')})
        isolated.start()
        self.addCleanup(isolated.stop)
        self.requests = []
        self.reply = dict(job=JOB)
        self.receipt_error = None
        self.status = dict(enabled=True, fleet=dict(jobs={}, keys=[], client_update=True))

    def send(self, profile, path, body=None):
        if path == cu.ENDPOINT:
            self.requests.append(body)
            if body['action'] == 'poll':
                return self.reply
            if self.receipt_error:
                raise self.receipt_error
            return {}
        return {'/api/storage/health': dict(mode='cloud', instance='example'),
                '/api/me': dict(user=dict(id='member')), '/api/sync/status': self.status,
                '/api/sync/round': {}, '/api/resources': [], '/api/rules': [],
                '/api/sync/complete': {}}[path]

    def process(self):
        with patch.object(cu.sys, 'platform', 'win32' if PLATFORM == 'Windows' else 'darwin'):
            cu.process(self.p, self.send, dr.VERSION)

    def test_only_enabled_bound_round_after_validated_identity(self):
        with patch.object(cu, 'process') as action:
            sc.run(self.p, self.send)
            sc.run(self.p, self.send, client_updates=True, dry_run=True)
            for changed in ({'_bound_archive': False}, {'url': 'https://other.example'}):
                sc.run(dict(self.p, **changed), self.send, client_updates=True)
            for changed in ({'expected_instance': 'wrong'}, {'user_id': 'wrong'}):
                with self.assertRaises(RuntimeError):
                    sc.run(dict(self.p, **changed), self.send, client_updates=True)
            for enabled, capability in [(False, True), (True, None), (True, 1)]:
                self.status['enabled'] = enabled
                self.status['fleet']['client_update'] = capability
                sc.run(self.p, self.send, client_updates=True)
            del self.status['fleet']
            sc.run(self.p, self.send, client_updates=True)
            action.assert_not_called()

    def test_failed_round_still_checks_once_inside_lock_and_preserves_error(self):
        locked = []
        def check(*args):
            with self.assertRaises(sc.SyncBusy), sc.device_lock(Path(self.p['state_dir'])):
                pass
            locked.append(True)
            raise RuntimeError('update service down')

        with patch.object(cu, 'process', side_effect=check):
            with patch.object(sc, 'inventory', side_effect=ValueError('archive error')):
                with self.assertRaisesRegex(ValueError, 'archive error'):
                    sc.run(self.p, self.send, client_updates=True)
            report = sc.run(self.p, self.send, client_updates=True)
        self.assertEqual(report['failed'], 0)
        self.assertEqual(locked, [True, True])

    def test_invalid_reply_never_runs(self):
        with patch.object(cu, '_update') as update:
            for reply in [{}, None, 'x', {'job': 7}, {'job': 'x' * 32}, {'job': '../file'},
                          {'job': JOB, 'command': 'do not execute'}, {'job': JOB, 'url': 'file:'}]:
                self.reply = reply
                self.process()
            update.assert_not_called()

    def test_offline_receipt_and_replayed_job_never_install_twice(self):
        self.receipt_error = OSError()
        with patch.object(cu, '_update', return_value=('updated', '', NEXT)) as update:
            with self.assertRaises(OSError):
                self.process()
            self.receipt_error = None
            self.reply = {}
            self.process()
            self.reply = dict(job=JOB)
            self.process()
            update.assert_called_once_with(PLATFORM, dr.VERSION)
        self.assertEqual(self.requests[0], dict(action='poll', device='dev_123',
                                                 platform=PLATFORM, version=dr.VERSION))
        receipts = [r for r in self.requests if r['action'] == 'finish']
        self.assertEqual(receipts, [dict(action='finish', device='dev_123', job=JOB, platform=PLATFORM,
                                         version=NEXT, result='updated', reason='')] * 3)

    def test_expired_unacknowledged_job_cannot_block_new_work(self):
        with patch.object(cu, '_update', side_effect=subprocess.TimeoutExpired(['test'], 1)) as update:
            self.receipt_error = OSError('offline')
            with self.assertRaises(OSError):
                self.process()
            self.assertEqual(self.requests[-1]['reason'], 'timeout')
            self.reply = dict(job='b' * 32)
            self.receipt_error = RuntimeError('云端接口拒绝请求 HTTP 409')
            self.process()
            self.assertEqual(self.requests[-1]['job'], 'b' * 32)
            self.assertEqual(update.call_count, 2)

    def test_network_error_does_not_leak_updater_output(self):
        self.assertEqual(cu._reason(b'fatal: unable to access https://example: timed out'), 'network')
        self.assertEqual(cu._reason('保留现场，有冲突'.encode()), 'changes')
        self.assertEqual(cu._reason(b'unknown issue'), 'error')

    def test_interrupted_process_keeps_terminal_marker(self):
        with patch.object(cu, '_update', side_effect=KeyboardInterrupt) as updater:
            with self.assertRaises(KeyboardInterrupt):
                self.process()
            self.process()
            updater.assert_called_once()
            self.assertEqual(self.requests[-1]['reason'], 'verify')


@unittest.skipUnless((sys.platform == 'win32' and PLATFORM == 'Windows') or
                     (sys.platform == 'darwin' and PLATFORM == 'macOS'), 'matching client OS required')
class RealUpdateTests(unittest.TestCase):
    def setUp(self):
        fx = fixture.TeamUpdateTests()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        self.fx = fx
        self.url = f'https://github.com/19507429700/agentos-{fixture.APP}.git'
        self.rewrite = 'url.' + fx.team.as_uri() + '.insteadOf'
        fx.git(fx.local, 'config', '--unset', self.rewrite)
        fx.write(fx.team, cu.VERSION_FILE, f"VERSION='{dr.VERSION}'")
        fx.commit(fx.team)
        fx.git(fx.local, 'pull', '--ff-only', fx.team.as_uri(), 'main')
        fx.write(fx.team, cu.VERSION_FILE, f"VERSION='{NEXT}'")
        fx.advance()
        fx.write(fx.local, fixture.PROFILE, '个人画像')
        fx.write(fx.local, 'spaces/me/kb/daily/周五.md', '私人笔记')
        self.root = patch.object(cu, 'ROOT', fx.local)
        self.root.start()
        self.addCleanup(self.root.stop)
        env = patch.dict(os.environ, fx.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        # Every subprocess, including the shipped Git fetch, is file-only.
        safe = cu._environment()
        safe.update({k: v for k, v in fx.env.items() if k.startswith('GIT_')})
        self.assertEqual(safe['GIT_ALLOW_PROTOCOL'], 'file')
        fix = patch.object(cu, '_environment', return_value=safe)
        fix.start()
        self.addCleanup(fix.stop)

    def update(self):
        # Local test redirect exists only within the real updater subprocess.
        launch = cu._launch
        def offline(argv, env):
            n = int(env['GIT_CONFIG_COUNT'])
            env = dict(env, GIT_CONFIG_COUNT=str(n + 1))
            env[f'GIT_CONFIG_KEY_{n}'] = self.rewrite
            env[f'GIT_CONFIG_VALUE_{n}'] = self.url
            return launch(argv, env)

        with patch.object(cu, '_launch', side_effect=offline):
            return cu._update(PLATFORM, dr.VERSION)

    def test_real_update_preserves_notes_and_current_version(self):
        profile = self.fx.local / fixture.PROFILE
        daily = self.fx.local / 'spaces/me/kb/daily/周五.md'
        raw = self.fx.local / fixture.RAW
        before = [f.read_bytes() for f in (profile, daily, raw)]
        self.assertEqual(self.update(), ('updated', '', NEXT))
        with patch.object(dr, 'VERSION', NEXT):
            self.assertEqual(self.update(), ('current', '', NEXT))
        self.assertEqual([f.read_bytes() for f in (profile, daily, raw)], before)

    def test_modified_code_blocks_merge(self):
        self.fx.write(self.fx.local, 'app.txt', 'local code')
        self.assertEqual(self.update(), ('failed', 'changes', dr.VERSION))

    def test_tamper_even_if_committed_and_local_url_override(self):
        with patch.object(cu, '_launch') as launch:
            self.fx.git(self.fx.local, 'config', self.rewrite, self.url)
            self.assertEqual(cu._update(PLATFORM, dr.VERSION)[1], 'verify')
            self.fx.git(self.fx.local, 'config', '--unset', self.rewrite)
            self.fx.write(self.fx.local, fixture.ENTRY, 'changed')
            self.fx.commit(self.fx.local)
            self.assertEqual(cu._update(PLATFORM, dr.VERSION)[1], 'verify')
            launch.assert_not_called()

    def test_local_pinned_mirror_cannot_replace_official_release(self):
        if PLATFORM == 'Windows':
            self.fx.git(self.fx.local, 'config', 'agentos.mirrorUrl', 'https://other.example/old')
            with patch.object(cu, '_launch') as launch:
                self.assertEqual(cu._update(PLATFORM, dr.VERSION)[1], 'verify')
                launch.assert_not_called()
        else:
            # This platform has no mirror option.
            self.assertNotIn(b'mirrorUrl', (self.fx.local / fixture.ENTRY).read_bytes())

    def test_zero_exit_without_target_is_not_success(self):
        self.fx.git(self.fx.local, 'fetch', self.fx.team.as_uri(), 'main')
        with patch.object(cu, '_launch', return_value=(0, b'UPDATE OK ' + b'0' * 40)):
            self.assertEqual(cu._update(PLATFORM, dr.VERSION)[1], 'verify')


if __name__ == '__main__':
    unittest.main()
