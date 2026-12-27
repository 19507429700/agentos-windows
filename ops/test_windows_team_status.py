"""Offline checks: no live tasks, files or member API calls."""
import json
import tempfile
from pathlib import Path
from unittest import TestCase, mock
from team_portal import device_status, member_sync, sync_client

class MemberStatus(TestCase):
    def test_fields(self):
        p=dict(device='win_'+'0'*24,token='DO_NOT_COPY',user_id='do_not_include')
        states=dict(scheduler='enabled',bridge='unknown',sharing='disabled',filename='private')
        with mock.patch.object(device_status,'request') as req:
            self.assertTrue(device_status.report(p,'failed',3,states))
            self.assertEqual(req.call_args.args[2],dict(device=p['device'],result='failed',failures=3,scheduler='enabled',bridge='unknown',sharing='disabled'))
            req.side_effect=RuntimeError('old website')
            self.assertFalse(device_status.report(p,'status',0,states))
    def test_checked_cycle(self):
        profile=dict(user_id='alice',device='win_'+'1'*24,roots={'raw':'mock'},sources=['ai'],expected_instance='dev')
        with tempfile.TemporaryDirectory() as t:
            home=Path(t).resolve()
            raw=home/'spaces/me/raw'
            raw.mkdir(parents=True)
            profile['roots']['raw']=str(raw)
            (home/'binding.dat').write_bytes(b'fake')
            with mock.patch.object(member_sync,'protect',return_value=json.dumps(profile)), mock.patch.object(member_sync,'validate'),mock.patch.object(device_status,'report') as rep, mock.patch.object(sync_client,'request') as req:
                req.side_effect=[dict(mode='cloud',instance='dev'),dict(user=dict(id='wrong'))]
                with self.assertRaises(RuntimeError):member_sync.cycle(home)
                rep.assert_not_called()
                req.side_effect=[dict(mode='cloud',instance='dev'),dict(user=dict(id='alice')),dict(enabled=True),[],[],dict(ok=True)]
                with mock.patch.object(sync_client,'inventory',return_value=[]):
                    member_sync.cycle(home)
                self.assertEqual([c.args[1] for c in rep.call_args_list],['running','ok'])
                self.assertEqual(req.call_args.args[1],'/api/sync/complete')
