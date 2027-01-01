"""Member-requested updates. The portal may supply only an opaque request ID."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile

from .sync_client import linked_path

ROOT = Path(__file__).resolve().parents[2]
ENDPOINT = '/api/sync/client-update'
VERSION_FILE = 'ops/team_portal/device_round.py'
JOB = re.compile('[0-9a-f]{32}')
REASONS = {'network', 'changes', 'unsupported', 'timeout', 'verify', 'error'}
# Pin the shipped entry points, including the PS5.1 BOM. Ignore only Git CRLF conversion.
SCRIPTS = {
    'Windows': ('ops/windows/team_update.ps1', '433e386e5d8a18d956f7602950edf81a95b6e97002f7ab4808f878f34668b2ac'),
    'macOS': ('Team-Update.command', '1f9106dc0a7b4d9c7bce101b0395ba23945a609c3849bc916e3b909ddbcc7d0c'),
}


def _environment():
    # No prompts, inherited repository overrides, hooks or non-HTTPS transports.
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(('GIT_', 'BASH_FUNC_', 'AGENTOS_UPDATE_'))
           and k.upper() not in ('BASH_ENV', 'ENV', 'CDPATH')}
    env.update(GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='Never',
               GIT_MERGE_AUTOEDIT='no', GIT_ALLOW_PROTOCOL='https',
               GIT_CONFIG_COUNT='4', GIT_CONFIG_KEY_0='core.hooksPath',
               GIT_CONFIG_VALUE_0=os.devnull, GIT_CONFIG_KEY_1='http.sslVerify',
               GIT_CONFIG_VALUE_1='true', GIT_CONFIG_KEY_2='credential.helper',
               GIT_CONFIG_VALUE_2='', GIT_CONFIG_KEY_3='core.fsmonitor',
               GIT_CONFIG_VALUE_3='false')
    return env


def _regular(name):
    p = ROOT
    for part in Path(name).parts:
        p = p / part
        if linked_path(p):
            return False
    return p.is_file()


def _argv(platform, entry):
    # Use the same verified PS file as the local entry.
    if platform == 'Windows':
        ps = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        return [str(ps), '-NoLogo', '-NonInteractive', '-NoProfile',
                '-ExecutionPolicy', 'Bypass', '-File', str(ROOT / entry)]
    return ['/bin/bash', str(ROOT / entry)]


def _launch(args, env):
    windows = sys.platform == 'win32'
    with subprocess.Popen(args, env=env, cwd=ROOT, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          start_new_session=not windows,
                          creationflags=subprocess.CREATE_NO_WINDOW if windows else 0) as child:
        try:
            output = child.communicate(timeout=240)[0]
        except subprocess.TimeoutExpired:
            try:
                if windows:
                    killer = Path(os.environ['SystemRoot']) / 'System32/taskkill.exe'
                    subprocess.run([str(killer), '/T', '/F', '/PID', str(child.pid)], timeout=10,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                else:
                    os.killpg(child.pid, signal.SIGKILL)
            finally:
                if child.poll() is None:
                    child.kill()
            raise
        return child.returncode, output


def _reason(data):
    msg = data.lower().decode('utf8', 'ignore') + data.decode('gb18030', 'ignore')
    if any(word in msg for word in ('冲突', '改动', '已暂存', '同名', '未完成的 git',
                                    '个人知识库', 'would be overwritten', 'index.lock')):
        return 'changes'
    if any(word in msg for word in ('连接失败', 'unable to access', 'could not resolve',
                                    'failed to connect', 'timed out', 'connection reset')):
        return 'network'
    return 'error'


def _update(platform, version):
    """No shell, input, command, filesystem location, version goal or URL from the portal."""
    entry, pin = SCRIPTS[platform]
    env = _environment()
    git = shutil.which('git', path=env.get('PATH'))
    if not git or linked_path(ROOT / '.git') or not (ROOT / '.git').is_dir() or not _regular(entry):
        return 'failed', 'unsupported', version

    def read(*args):
        return subprocess.run([git, *args], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
                              timeout=15).stdout

    def checked_file(name, ref):
        if not _regular(name):
            raise ValueError('path')
        raw = (ROOT / name).read_bytes().replace(b'\r\n', b'\n')
        if read('show', ref + ':' + name).replace(b'\r\n', b'\n') != raw:
            raise ValueError('content')
        return raw

    def actual(ref):
        match = re.search(rb"""(?m)^VERSION\s*=\s*['"](\d+\.\d+\.\d+)['"]\s*$""",
                          checked_file(VERSION_FILE, ref))
        if not match:
            raise ValueError('version')
        return match[1].decode('ascii')

    if not ROOT.samefile(read('rev-parse', '--show-toplevel').strip().decode('utf8')):
        return 'failed', 'unsupported', version
    before = read('rev-parse', '--verify', 'HEAD^{commit}').strip()
    if hashlib.sha256(checked_file(entry, 'HEAD')).hexdigest() != pin or actual('HEAD') != version:
        return 'failed', 'verify', version
    read('ls-files', '--error-unmatch', '--', entry, VERSION_FILE)
    # Check before invoking the updater even on consoles unable to display its messages.
    exclude = (':(top,glob,exclude)spaces/me/kb/**/*.[mM][dD]',
               ':(top,glob,exclude)spaces/me/kb/templates/**/*.[dD][oO][cC][xX]',
               ':(top,glob,exclude)spaces/me/kb/**/.gitkeep')
    if read('diff', '--name-only', '--no-ext-diff', '-z', 'HEAD', '--', '.', *exclude):
        return 'failed', 'changes', version
    # Reject URL rewrites and locally pinned mirror fallbacks for an unattended update.
    name = 'windows' if platform == 'Windows' else 'mac'
    url = 'https://github.com/19507429700/agentos-' + name + '.git'
    if read('ls-remote', '--get-url', url).strip() != url.encode('ascii'):
        return 'failed', 'verify', version
    if b'agentos.mirrorurl' in read(
            'config', '--local', '--name-only', '--list', '-z').lower().split(b'\0'):
        return 'failed', 'verify', version
    code, log = _launch(_argv(platform, entry), env)
    if code:
        return 'failed', _reason(log), version
    target = read('rev-parse', '--verify', 'FETCH_HEAD^{commit}').strip()
    line = log.rstrip().split(b'\n')[-1]
    if not re.fullmatch(rb'[0-9a-f]{40}', target) or not line.startswith(b'UPDATE OK') or target not in line:
        return 'failed', 'verify', version
    after = read('rev-parse', '--verify', 'HEAD^{commit}').strip()
    read('merge-base', '--is-ancestor', target.decode('ascii'), 'HEAD')
    # Personal backup commits may diverge. The installed code must match the release.
    if read('diff', '--name-only', '--no-ext-diff', '-z', target.decode('ascii'), 'HEAD',
            '--', '.', *exclude):
        return 'failed', 'verify', version
    deployed = actual('HEAD')
    if (actual(target.decode('ascii')) != deployed or
            tuple(map(int, deployed.split('.'))) < tuple(map(int, version.split('.')))):
        return 'failed', 'verify', version
    return ('current' if before == after else 'updated'), '', deployed


def _save(path, receipt):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode='w', encoding='ascii') as f:
        json.dump(receipt, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def process(profile, send, version):
    """Called only under the sync lock after a verified, enabled, bound member round."""
    platform = {'win32': 'Windows', 'darwin': 'macOS'}.get(sys.platform)
    if not platform:
        return
    key = '\0'.join(profile[k] for k in ('expected_instance', 'user_id', 'device'))
    state = Path(profile['state_dir']) / ('update-' + hashlib.sha256(key.encode()).hexdigest()[:24])
    state.mkdir(mode=0o700, exist_ok=True)
    if linked_path(state) or not state.is_dir():
        return
    common = dict(device=profile['device'], platform=platform)

    def finish(path):
        if linked_path(path):
            return
        try:
            data = json.loads(path.read_text('ascii'))
            result, reason, installed = data['result'], data['reason'], data['version']
        except (ValueError, TypeError, KeyError):
            return
        if not all(isinstance(v, str) for v in (result, reason, installed)):
            return
        if not JOB.fullmatch(path.stem) or not re.fullmatch(r'\d+\.\d+\.\d+', installed):
            return
        if not ((result == 'failed' and reason in REASONS) or
                (result in ('updated', 'current') and reason == '')):
            return
        body = dict(common, action='finish', job=path.stem, version=installed,
                    result=result, reason=reason)
        try:
            send(profile, ENDPOINT, body)
        except RuntimeError as error:
            # An expired or superseded job must not block later requests.
            if not str(error).endswith('HTTP 409'):
                raise
        if path.suffix == '.pending':
            os.replace(path, path.with_suffix('.done'))

    # Lost replies and interrupted processes never cause a second installation.
    for pending in state.glob('*.pending'):
        finish(pending)
    reply = send(profile, ENDPOINT, dict(common, action='poll', version=version))
    if not isinstance(reply, dict) or set(reply) != {'job'}:
        return
    job = reply['job']
    if not isinstance(job, str) or not JOB.fullmatch(job):
        return
    pending = state / (job + '.pending')
    done = pending.with_suffix('.done')
    if pending.exists():
        return
    if done.exists():
        finish(done)
        return
    _save(pending, dict(result='failed', reason='verify', version=version))
    try:
        result, reason, installed = _update(platform, version)
    except subprocess.TimeoutExpired:
        result, reason, installed = 'failed', 'timeout', version
    except (ValueError, subprocess.CalledProcessError):
        result, reason, installed = 'failed', 'verify', version
    except Exception:
        result, reason, installed = 'failed', 'error', version
    _save(pending, dict(result=result, reason=reason, version=installed))
    finish(pending)
