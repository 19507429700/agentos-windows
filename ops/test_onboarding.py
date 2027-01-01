"""Run the real wizard state machine and local mirror against an isolated cloud."""
import sys,os,json,tempfile,subprocess,time,unittest
from pathlib import Path
from unittest.mock import patch
from team_portal import onboarding as setup,review_transfer as tr,notebook_mirror as nb,device_round as dr


class Onboarding(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=self.root=Path(tmp.name).resolve()
        # Never consult the real user's Feishu marker, home, or setup receipts.
        dirs = dict(HOME=str(root), USERPROFILE=str(root), APPDATA=str(root),
                    LOCALAPPDATA=str(root), AGENTOS_STATE_DIR=str(root/'.agentos'),
                    AGENTOS_RAW=str(root/'spaces/me/raw'))
        for ctx in (patch.dict(os.environ, dirs), patch.object(Path, 'home', return_value=root)):
            ctx.start()
            self.addCleanup(ctx.stop)
        os.environ.pop('AGENTOS_CHECK_WRAPPER', None)
        self.health = dict(instance='demo', mode='cloud', personal_device=True,
                           feishu_device_budget=True)
        raw=root/'spaces/me/raw'
        raw.mkdir(parents=True)
        self.kb=raw.parent/'kb'
        self.kb.mkdir()
        (self.kb/'profile.md').write_text('fixture-private','utf8')
        self.p=dict(user_id='a1',device='win_'+'e'*24,expected_instance='demo',state_dir=str(root/'device'),roots={'raw':str(raw)})
        self.device=dr.digest('a1\0'+self.p['device'])[:24]
        self.state=nb.home(self.p)/'state.json'
        self.sync=dict(enabled=True,fleet={'last_success':{self.device:time.time()},'jobs':{},'setup_receipt':True})
        self.cloud=dict(imported=None,enabled=False,count=0,updated=None)
        self.ops=[]
        self.model=True
        self.archive={}
        self.fail=''
        for module,key,value in [(tr,'STATE',root/'markers'),(setup,'request',self.api),(tr,'request',self.api)]:
            ctx=patch.object(module,key,value)
            ctx.start()
            self.addCleanup(ctx.stop)
        ctx=patch.object(tr,'stop_local')
        self.stop=ctx.start()
        self.addCleanup(ctx.stop)

    def api(self,p,path,body=None):
        if path=='/api/sync/status':return self.sync
        if path=='/api/me':return {'user':{'id':'a1'}}
        if path=='/api/storage/health':return self.health
        if path=='/api/model':return {'has_key':self.model}
        self.assertEqual(path,'/api/personal-review')
        if not body:return dict(self.cloud)
        op=body['op']
        self.ops.append(op)
        if op=='stage':
            self.assertIs(body['consent'],True)
            self.archive=body['files']
            return dict(verified=len(self.archive),manifest='' if self.fail=='stage' else tr.manifest(self.archive))
        if op=='activate':
            self.stop.assert_called_once()
            self.cloud.update(imported=1,enabled=True,count=len(self.archive),updated=2)
            if self.fail=='activate':raise TimeoutError()
            return dict(manifest=tr.manifest(self.archive))
        if op=='pull':return dict(files=self.archive,more=False)
        raise AssertionError(op)

    def wizard(self,*inputs):
        with patch('builtins.input',side_effect=inputs):
            choice=setup.configure(self.p)
        self.assertEqual(choice,setup.status(self.p))
        return choice

    def test_blank_or_eof_is_not_consent_or_success(self):
        for sequence in (['','',''],[EOFError()],['?','1',' ']):
            choice=self.wizard(*sequence)
            self.assertEqual(choice,'pending')
            with self.assertRaises(SystemExit) as exc:setup.finish(choice)
            self.assertEqual(exc.exception.code,2)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.ops)
        self.stop.assert_not_called()

    def test_noninteractive(self):
        with patch.object(sys,'stdin') as pipe:
            pipe.isatty.return_value=False
            with self.assertRaises(SystemExit) as exc:setup.require_terminal()
            self.assertEqual(exc.exception.code,2)

    def test_fresh_archive_without_kb(self):
        self.kb.rename(self.kb.with_name('not-in-scope'))
        self.assertEqual(self.wizard('Y'),'configured')
        self.assertEqual(self.archive,{})
        self.assertEqual(self.ops,['stage','activate'])
        self.assertFalse(self.kb.exists())

    def test_missing_archive_is_not_a_new_install(self):
        with self.assertRaises(FileNotFoundError):
            tr.read(self.root/'absent'/'kb')
        self.kb.rename(self.kb.with_name('other'))
        self.kb.write_text('invalid','utf8')
        with self.assertRaises(ValueError):
            tr.read(self.kb)
        self.assertFalse(self.ops)

    def test_no_then_reopen(self):
        self.assertEqual(self.wizard('no'),'declined')
        self.assertFalse(self.ops)
        self.assertEqual(self.wizard('','yes',''),'configured')
        self.assertEqual(self.ops,['stage','activate'])
        self.assertEqual(self.wizard(''),'configured')
        self.assertEqual(self.ops,['stage','activate'])

    def test_old_device_existing_state_never_reuploads(self):
        self.cloud.update(imported=1,enabled=True)
        self.state.parent.mkdir(parents=True)
        nb.save(self.state,dict(known={},pushed={},repo='owner/keep'))
        self.assertEqual(self.wizard(''),'configured')
        self.assertFalse(self.ops)
        self.assertEqual(json.loads(self.state.read_text())['repo'],'owner/keep')
        self.stop.assert_not_called()

    def test_stale_state_cannot_prove_handoff(self):
        self.state.parent.mkdir(parents=True)
        nb.save(self.state,dict(known={},pushed={}))
        self.assertEqual(self.wizard('N'),'declined')
        self.assertFalse(self.ops)

    def test_new_device_preserves_pause(self):
        self.cloud.update(imported=1,enabled=False)
        self.assertEqual(self.wizard('Y',''),'configured')
        self.assertFalse(self.cloud['enabled'])
        self.assertFalse(self.ops)
        self.stop.assert_called_once()

    def test_optional_backup_failure_keeps_sync(self):
        self.assertEqual(self.wizard('Y'),'configured')
        with patch.object(nb,'private',side_effect=ValueError('fixture')), patch('builtins.input',return_value='owner/repo'):
            with self.assertRaises(SystemExit) as exc:
                setup.optional(self.p,'backup',self.fail_unexpected_bot)
        self.assertEqual(exc.exception.code,3)
        self.assertEqual(setup.status(self.p),'configured')
        self.assertEqual(self.ops,['stage','activate'])

    def fail_unexpected_bot(self):
        raise AssertionError('unexpected migration')

    def test_standard_setup_asks_once_then_no_prompts(self):
        with patch('builtins.input',return_value='YES') as prompt, patch.object(nb,'configure_backup') as backup:
            self.assertEqual(setup.configure(self.p),'configured')
            prompt.assert_called_once()
            prompt.reset_mock()
            self.assertEqual(setup.configure(self.p),'configured')
            prompt.assert_not_called()
            backup.assert_not_called()
        self.assertEqual(self.ops,['stage','activate'])

    def test_extra_options_require_correct_scope(self):
        with patch('builtins.input') as prompt:
            for action in ('documents','backup','unknown'):
                with self.assertRaises(RuntimeError):
                    setup.optional(dict(self.p,sources=['ai']),action,self.fail_unexpected_bot)
            prompt.assert_not_called()
        with patch('builtins.input',return_value=''):
            setup.optional(self.p,'bot',self.fail_unexpected_bot)
        self.assertFalse(self.ops)

    def test_documents_choice_is_separate_and_kept_on_rerun(self):
        from team_portal.sync_client import include_documents
        p=dict(self.p,sources=['feishu'])
        state=Path(p['state_dir'])
        def configure(answer, expected):
            with patch('builtins.input',return_value=answer):
                setup.optional(p,'documents',self.fail_unexpected_bot)
            self.assertEqual(include_documents(p,state),expected)
        configure('yes',True)
        configure('',True)
        with patch('builtins.input',return_value='Y') as prompt:
            self.assertEqual(setup.configure(p),'configured')
            prompt.assert_called_once()
        self.assertTrue(include_documents(p,state))
        configure('NO',False)

    def test_pause_sync(self):
        self.sync['enabled']=False
        with self.assertRaises(SystemExit):self.wizard('Y')
        self.assertFalse(self.ops)

    def test_absent_model(self):
        self.model=False
        self.assertEqual(self.wizard('YES'),'failed')
        self.stop.assert_not_called()
        self.assertFalse(self.ops)

    def test_stage_fails_before_scheduler(self):
        self.fail='stage'
        self.assertEqual(self.wizard('Y'),'failed')
        self.stop.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_uncertain_activation_no_double_submit(self):
        self.fail='activate'
        self.assertEqual(self.wizard('Y'),'failed')
        self.assertEqual(self.wizard('Y',''),'configured')
        self.assertEqual(self.ops,['stage','activate'])

    def test_stale_confirmation(self):
        def answer(prompt):
            (self.kb/'profile.md').write_text('changed','utf8')
            return 'Y'
        with patch('builtins.input',side_effect=answer):
            self.assertEqual(setup.configure(self.p),'failed')
        self.assertFalse(self.ops)


    def test_first_round_wait_is_bounded_and_not_an_error(self):
        import io,contextlib
        self.sync['fleet']['last_success']={}
        self.assertEqual(self.wizard('y',''),'configured')
        receipt=self.state.parent/'setup.json'
        snapshot=receipt.read_bytes()
        def check(code,words):
            out=io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(setup.inspect(self.p,'enabled'),code)
            self.assertIn(words,out.getvalue())
        check(3,'WAITING FIRST SYNC')
        self.assertEqual(receipt.read_bytes(),snapshot)
        self.assertEqual(setup.inspect(self.p,'disabled'),2)
        self.sync['enabled']=False
        check(2,'CHECK INCOMPLETE')
        self.sync['enabled']=True
        with patch.object(setup.time,'time',return_value=time.time()+2000):
            check(2,'CHECK INCOMPLETE')
            self.assertEqual(setup.configure(self.p),'configured')
            check(2,'CHECK INCOMPLETE')
        nb.save(self.state,dict(known={},pushed={},conflicts=['conflict']))
        check(2,'CHECK INCOMPLETE')
        nb.save(self.state,dict(known={},pushed={}))
        setup.round_result(self.p,'failed')
        check(2,'CHECK INCOMPLETE')
        self.assertEqual(self.ops,['stage','activate'])

    def check_result(self, code, label, scheduler='enabled', wrapper=False):
        import io, contextlib
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            if wrapper:
                with patch.dict(os.environ, {'AGENTOS_CHECK_WRAPPER':'1'}):
                    actual = setup.command_check(self.p, scheduler)
            else:
                actual = setup.inspect(self.p, scheduler)
        self.assertEqual(actual, code, out.getvalue())
        labels = ('CHECK OK', 'CHECK INCOMPLETE', 'WAITING FIRST SYNC', 'SYNC ONLY')
        self.assertEqual([s for s in labels if s in out.getvalue()], [label], out.getvalue())

    def test_isolated_home_and_real_budget_guard(self):
        self.assertEqual(Path.home(), self.root)
        self.assertFalse(setup.needs_feishu_budget())
        self.assertEqual(self.wizard('Y'), 'configured')
        nb.cycle(self.p, self.api, {})
        self.health.pop('feishu_device_budget')
        self.check_result(0, 'CHECK OK')
        marker = self.root/'.agentos/feishu_user_token.json'
        marker.parent.mkdir(exist_ok=True)
        marker.write_text('not a credential', 'utf8')
        self.assertTrue(setup.needs_feishu_budget())
        self.check_result(2, 'CHECK INCOMPLETE')
        self.health['feishu_device_budget'] = False
        self.check_result(2, 'CHECK INCOMPLETE')
        self.health['feishu_device_budget'] = True
        self.check_result(0, 'CHECK OK')
        self.assertEqual(marker.read_text('utf8'), 'not a credential')

    def test_sync_only_first_round_and_status_are_per_device_and_read_only(self):
        self.model = False
        self.sync['fleet']['last_success'] = {'other':time.time()}
        self.assertEqual(self.wizard('N'), 'declined')
        receipt = self.state.parent/'setup.json'
        snapshot = receipt.read_bytes()
        since = json.loads(snapshot)['await_since']
        with patch.object(setup.time, 'time', return_value=since+1799):
            self.assertEqual(self.wizard('N'), 'declined')
            self.check_result(3, 'WAITING FIRST SYNC')
            self.check_result(13, 'WAITING FIRST SYNC', wrapper=True)
        self.assertEqual(snapshot, receipt.read_bytes())
        with patch.object(setup.time, 'time', return_value=since+1800):
            self.check_result(2, 'CHECK INCOMPLETE')
        for task in ('absent', 'disabled', 'unknown'):
            self.check_result(2, 'CHECK INCOMPLETE', task)
        self.sync['enabled'] = False
        self.check_result(2, 'CHECK INCOMPLETE')
        self.sync['enabled'] = True
        self.sync['fleet']['last_success'][self.device] = time.time()
        setup.round_result(self.p, 'ok')
        self.assertNotIn('await_since', json.loads(receipt.read_bytes()))
        snapshot = receipt.read_bytes()
        with patch.object(setup, 'request', return_value=self.sync) as call:
            self.check_result(0, 'SYNC ONLY')
            call.assert_called_once_with(self.p, '/api/sync/status')
        self.check_result(10, 'SYNC ONLY', wrapper=True)
        self.assertEqual(snapshot, receipt.read_bytes())
        self.check_result(2, 'CHECK INCOMPLETE', 'disabled')
        with patch.object(setup.time, 'time', return_value=time.time()+1801):
            self.check_result(2, 'CHECK INCOMPLETE')
        self.assertEqual(self.ops, [])
        self.assertFalse(self.state.exists())

    def test_sync_only_failure_is_not_hidden_or_rearmed(self):
        self.sync['fleet']['last_success'] = {}
        self.assertEqual(self.wizard('N'), 'declined')
        for outcome in ('failed', 'paused'):
            dr.notify(dict(self.p, _bound_archive=True), None, {}, outcome)
            self.check_result(2, 'CHECK INCOMPLETE')
            self.assertEqual(self.wizard('N'), 'declined')
            self.check_result(2, 'CHECK INCOMPLETE', wrapper=True)
            self.sync['fleet']['last_success'][self.device] = time.time()
            self.check_result(2, 'CHECK INCOMPLETE')
            dr.notify(dict(self.p, _bound_archive=True), None, {}, 'ok')
            self.check_result(0, 'SYNC ONLY')

    def test_old_sync_only_receipt_with_recent_round(self):
        self.state.parent.mkdir(parents=True, exist_ok=True)
        nb.save(self.state.parent/'setup.json', {'setup':'declined'})
        self.check_result(0, 'SYNC ONLY')
        self.sync['fleet']['last_success'] = {}
        self.check_result(2, 'CHECK INCOMPLETE')

    def test_mirror_then_read_only_check(self):
        self.assertEqual(self.wizard('y',''),'configured')
        self.assertEqual(setup.inspect(self.p,'enabled'),2)
        metrics={}
        nb.cycle(self.p,self.api,metrics)
        self.assertEqual(metrics['mirror'],'ok')
        self.assertEqual(setup.inspect(self.p,'enabled'),0)
        self.assertEqual(setup.inspect(self.p,'disabled'),2)
        nb.cycle(self.p,self.api,{})
        self.sync['fleet']['last_success']={'another-device':time.time()}
        self.assertEqual(setup.inspect(self.p,'enabled'),2)
        self.sync['fleet']['last_success']={self.device:time.time()-1900}
        self.assertEqual(setup.inspect(self.p,'enabled'),2)
        self.sync['fleet']['last_success']={self.device:time.time()}
        (self.state.parent/'kb/profile.md').write_text('changed','utf8')
        self.assertEqual(setup.inspect(self.p,'enabled'),2)
        self.assertEqual(self.ops,['stage','activate','pull'])

    def test_flags_and_account_isolation(self):
        self.wizard('N')
        self.assertEqual(setup.status(dict(self.p,user_id='b1')),'pending')
        for fleet,expected in [(self.sync['fleet'],'declined'),({'jobs':{}},None)]:
            out=[]
            dr.start(self.p,lambda p,path,b:out.append(b),{'fleet':fleet},{'info':{}})
            self.assertEqual(out[0]['info'].get('setup'),expected)
            self.assertNotIn('fixture-private',json.dumps(out))

    def test_sync_only_native_launcher_status_and_return_code(self):
        # Exercise the real entry scripts and checker with a fake device and local status.
        import shutil, venv
        ops = Path(__file__).resolve().parent
        install = self.root/'test client'
        command = 'Team-Cloud.cmd' if sys.platform == 'win32' else 'Team-Cloud.command'
        if sys.platform not in ('win32','darwin') or not (ops.parent/command).is_file():
            self.skipTest('requires the matching launcher')
        install.mkdir()
        venv.EnvBuilder(with_pip=False).create(str(self.root/'.agentos/venv'))
        shutil.copy2(ops.parent/command, install/command)
        if sys.platform == 'win32':
            entry = install/'ops/windows/team_cloud.py'
            entry.parent.mkdir(parents=True)
            shutil.copy2(ops/'windows/install.ps1', entry.parent/'install.ps1')
            args = [str(install/command), 'check']
        else:
            entry = install/'ops/team_portal/mac.py'
            entry.parent.mkdir(parents=True)
            (entry.parent/'__init__.py').write_text(
                '__path__.append(' + repr(str(ops/'team_portal')) + ')', 'utf8')
            args = ['/bin/bash', str(install/command), 'check']
        entry.write_text('import sys, os, json\nsys.path.insert(0, ' + repr(str(ops)) + ')\n' +
                         'from team_portal import onboarding as ob\n' +
                         'assert sys.argv[1:] == ["check"]\n' +
                         'ob.request = lambda p, path: json.loads(os.environ["TEST_SYNC"])\n' +
                         'raise SystemExit(ob.command_check(' + repr(self.p) +
                         ', os.environ["TEST_TASK"]))\n', 'utf8')
        self.sync['fleet']['last_success'] = {}
        self.assertEqual(self.wizard('N'), 'declined')
        for task, code, expected in [('enabled',3,b'WAITING FIRST SYNC'),
                                     ('absent',2,b'CHECK INCOMPLETE'), ('enabled',0,b'SYNC ONLY')]:
            if not code:
                self.sync['fleet']['last_success'][self.device] = time.time()
            env = dict(os.environ, TEST_SYNC=json.dumps(self.sync), TEST_TASK=task,
                       PSModuleAnalysisCachePath=str(self.root/'test-cache'))
            result = subprocess.run(args, cwd=install, env=env, stdin=subprocess.DEVNULL,
                                    capture_output=True, timeout=35)
            self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
            self.assertEqual(result.stdout.count(expected), 1, result.stdout)
            self.assertNotIn(b'CHECK OK', result.stdout)

    def test_member_guides_agree_on_check_results(self):
        docs = Path(__file__).resolve().parents[1]/'docs'
        tables = []
        for name in ('member-setup.md', 'member-ai.md'):
            guide = (docs/name).read_text('utf8')
            table = guide.split('| `Team-Cloud check`', 1)[1].split('\n\n', 1)[0]
            for caption, code in [('SYNC ONLY',0), ('CHECK OK',0),
                                  ('WAITING FIRST SYNC',3), ('CHECK INCOMPLETE',2)]:
                self.assertIn(f'| `{caption}`（{code}） |', table)
            tables.append(table)
        self.assertEqual(*tables)

    def test_real_command_refuses_pipe_without_setup(self):
        ops=Path(__file__).resolve().parent
        env=dict(os.environ,USERPROFILE=str(self.root),LOCALAPPDATA=str(self.root),HOME=str(self.root))
        if (ops/'windows').is_dir():
            cmd=[sys.executable,'-B','-X','utf8',str(ops/'windows/team_cloud.py'),'setup']
            if sys.platform=='win32':
                target=self.root/'.agentos/venv/Scripts'
                target.mkdir(parents=True)
                # Use the running Python installation via a standard isolated venv.
                import venv
                venv.EnvBuilder(with_pip=False).create(str(target.parent))
                cmd=[str(ops.parent/'Team-Cloud.cmd')]
        elif sys.platform=='darwin':
            cmd=['bash',str(ops.parent/'Team-Cloud.command')]
        else:
            self.skipTest('macOS entrypoint on native CI')
        result=subprocess.run(cmd,cwd=ops,env=env,input=b'YES\nYES\n',capture_output=True,timeout=20)
        self.assertEqual(result.returncode,2,(result.stdout,result.stderr))
        self.assertIn(b'check',result.stdout)
        self.assertFalse((self.root/'AgentOS-TeamSync/binding.dat').exists())
        self.assertFalse((self.root/'.agentos/team-cloud/device.json').exists())
