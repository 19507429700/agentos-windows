"""Offline upgrade checks. No production profile, task scheduler or network calls."""
import json
from pathlib import Path
import sys
import tempfile
from unittest import TestCase, mock
sys.path.insert(0,str(Path(__file__).parent/'windows'))
import team_cloud as t
from contextlib import ExitStack, redirect_stdout
from io import StringIO
from team_portal import onboarding, notebook_mirror as nb, sync_client
from io import BytesIO
from urllib.error import HTTPError
from team_portal.member_sync import explain_http
from team_portal.sync_client import run


class Transfer(TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        (self.root/'bridge.env').write_text('FEISHU_APP_ID=demo_app\nOWNER_OPEN_ID=demo_user\nFEISHU_APP_SECRET=fake-value-only\nOTHER=omit','utf8')
        self.cfg={'app_id':'demo_app','open_id':'demo_user','enabled':True,'has_secret':True,'verified':True}
        self.log=[]
        self.enabled=False
        self.tasks=[]
        self.failure=''
    def api(self,path,body=None):
        self.log.append((path,body))
        if path=='/api/model':return {'has_key':True}
        if path=='/api/feishu/agent':
            if body:
                if self.failure=='rejected':raise RuntimeError('rejected')
                self.enabled=body['enabled']
                if self.failure=='timeout':raise OSError('timeout')
            return {'enabled':self.enabled,'capabilities':sorted(t.REQUIRED_TOOLS),'processing_receipt':True}
        if path=='/api/feishu/config':
            if body:
                self.assertEqual(set(body),{'app_id','open_id','app_secret','enabled'})
                return {'verification_required':True}
            return self.cfg
        if path=='/api/feishu/send-code':return {}
        if path=='/api/feishu/verify':
            if body['code']!='00000001': raise RuntimeError('wrong code')
            self.cfg['verified']=True
            return {}
        self.fail(path)
    def switch(self):
        t.migrate(self.root,self.api,self.tasks.append,lambda _:'00000001')
    def test_no_resend_and_switch_back(self):
        self.switch()
        self.assertTrue(self.enabled)
        self.assertEqual(self.tasks,['StopBridge'])
        self.assertFalse(any('send-code' in url or 'app_secret' in (payload or {}) for url,payload in self.log))
        (self.root/'bridge-cutover.json').touch()
        t.restore(self.root,self.root,self.api,self.tasks.append)
        self.assertFalse(self.enabled)
        self.assertEqual(self.tasks[-1],'RestoreBridge')
    def test_first_bind_only_specific_fields(self):
        self.cfg.update(verified=False,has_secret=False)
        self.switch()
        self.assertTrue(self.enabled)
        self.assertIn('/api/feishu/verify',[k for k,v in self.log])
    def test_declined_enable_restores_local(self):
        self.failure='rejected'
        with self.assertRaises(t.SetupError):self.switch()
        self.assertEqual(self.tasks,['StopBridge','RestoreBridge'])
    def test_timeout_after_commit(self):
        self.failure='timeout'
        self.switch()
        self.assertEqual(self.tasks,['StopBridge'])
    def test_account_conflict_no_cutover(self):
        self.cfg.update(open_id='different')
        with self.assertRaises(t.SetupError):self.switch()
        self.assertEqual(self.tasks,[])
    def test_no_model_no_cutover(self):
        with self.assertRaises(t.SetupError):t.migrate(self.root,lambda path:{'has_key':False},self.tasks.append)
        self.assertEqual(self.tasks,[])
    def test_missing_capability_keeps_local(self):
        def incomplete(path):
            result=self.api(path)
            if path=='/api/feishu/agent':
                result['capabilities'].remove('pdf')
            return result
        with self.assertRaisesRegex(t.SetupError,'pdf'):
            t.migrate(self.root,incomplete,self.tasks.append)
        self.assertEqual(self.tasks,[])
    def test_uncertain_result_never_starts_second_receiver(self):
        def disconnect(path,body=None):
            if self.tasks and path=='/api/feishu/agent':
                raise OSError('offline')
            return self.api(path,body)
        with self.assertRaisesRegex(t.SetupError,'暂时无法确认'):
            t.migrate(self.root,disconnect,self.tasks.append)
        self.assertEqual(self.tasks,['StopBridge'])
    def test_bad_code_no_cutover(self):
        self.cfg.update(verified=False)
        with self.assertRaises(RuntimeError):t.migrate(self.root,self.api,self.tasks.append,lambda _: '99999999')
        self.assertEqual(self.tasks,[])
    def test_retire_only_teamchat(self):
        path=self.root/'team-sharing.json'
        path.write_text('{"enabled":true,"hidden":["test"]}')
        t.retire_sharing(self.root,self.tasks.append)
        self.assertEqual(self.tasks,['RetireSharing'])
        self.assertEqual(json.loads(path.read_text()),{'enabled':False,'hidden':['test']})
    def test_once_and_only_once_login(self):
        root=self.root/'spaces/me/raw'
        root.mkdir(parents=True)
        home=self.root/'state'
        login=mock.Mock(return_value=dict(user_id='aa',expected_instance='demo',device='dev',token='test-only'))
        def api(p,path):
            return {'instance':'demo','user':{'id':'aa','role':'member'}}
        with mock.patch.object(t,'enroll',login),mock.patch.object(t,'request',api),mock.patch.object(t,'protect',lambda b,*args:b):
            first=t.bind(self.root,home,lambda _: 'aa',lambda _:'test-password')
            second=t.bind(self.root,home,self.fail,self.fail)
            self.assertEqual(first,second)
            self.assertEqual(login.call_count,1)
            self.assertEqual(first['sources'],['ai','feishu','wechat'])
            self.assertFalse(first['include_files'])
            with mock.patch.object(t,'request',lambda p,path:{'instance':'wrong'}):
                with self.assertRaises(t.SetupError):t.bind(self.root,home,self.fail,self.fail)

    def test_403_messages_distinguish_login_and_session(self):
        def err(reason):
            return HTTPError('https://example.org',403,'',{},BytesIO(json.dumps({'error':reason}).encode()))
        self.assertIn('账号或密码错误',explain_http('/api/login',err('账号或密码错误')))
        self.assertIn('申请同步凭据',explain_http('/api/token',err('会话校验失败，请刷新')))
        self.assertNotIn('sensitive',explain_http('/api/login',err('sensitive')))
    def test_only_changed_dialogs_and_referenced_assets(self):
        raw=self.root/'spaces/me/raw'
        for folder in ('ai','wechat/2026-01-01','wechat/images/2026-01-01','feishu/2026-01-01','mail'):
            (raw/folder).mkdir(parents=True)
        chat=raw/'ai/codex-0123456789abcdef.md'
        chat.write_text('hello',encoding='utf8')
        (raw/'mail/private.md').write_text('no')
        (raw/'ai/notes.pptx').write_bytes(b'no')
        for name in ('demo.jpg','unused.jpg'):
            (raw/'wechat/images/2026-01-01'/name).write_bytes(b'image')
        text='# Test\n- 会话: demo\n'
        (raw/'wechat/2026-01-01/one.md').write_text(text+
            '- 08:00 我：[图片] 可看：raw/wechat/images/2026-01-01/demo.jpg',encoding='utf8')
        (raw/'feishu/2026-01-01/one.md').write_text(text,encoding='utf8')
        profile=dict(user_id='sam',roots={'raw':str(raw)},state_dir=str(self.root/'sync'),
                     sources=['ai','wechat','feishu'],device='test',expected_instance='demo')
        uploaded=[]
        def send(p,path,body=None):
            if path=='/api/storage/health':return dict(mode='cloud',instance='demo',chat_attachments=True)
            if path=='/api/me':return {'user':{'id':'sam'}}
            if path=='/api/sync/status':return {'enabled':True}
            if path=='/api/sync/blob':return {'complete':True}
            if path=='/api/sync/item':
                uploaded.append(body['external_id'])
                return {'status':'updated'}
            if path in ('/api/rules','/api/resources','/api/sync/complete'):return []
            self.fail(path)
        self.assertEqual(run(profile,send)['uploaded'],4)
        self.assertTrue(all(x.startswith('conversation:') for x in uploaded[:3]))
        self.assertIn('raw/wechat/images/2026-01-01/demo.jpg',uploaded)
        self.assertEqual(run(profile,send)['unchanged'],4)
        chat.write_text('hello again',encoding='utf8')
        self.assertEqual(run(profile,send)['uploaded'],1)
        self.assertEqual(uploaded[-1],'conversation:codex:0123456789abcdef')


class TeamCloudEntry(TestCase):
    """Run the actual command dispatcher and consent flow with a private fixture."""
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        use = stack.enter_context
        self.root = Path(use(tempfile.TemporaryDirectory())).resolve()
        raw = self.root/'spaces/me/raw'
        (raw/'ai').mkdir(parents=True)
        (raw/'feishu').mkdir()
        (raw.parent/'kb').mkdir()
        self.home = self.root/'AgentOS-TeamSync'
        self.home.mkdir()
        p = dict(user_id='member', expected_instance='demo', device='win_'+'e'*24,
                 sources=['ai','feishu'], roots={'raw':str(raw)}, state_dir=str(self.home))
        self.mirror = nb.home(p)
        self.state = self.mirror/'state.json'
        self.output = use(redirect_stdout(StringIO()))
        self.ask = use(mock.patch('builtins.input', side_effect=[]))
        use(mock.patch.object(onboarding, 'require_terminal'))
        self.cloud = dict(imported=None, enabled=False, updated=None, count=0)
        self.routes = {'/api/storage/health':{'instance':'demo'},
                  '/api/me':{'user':{'id':'member','role':'member'}},
                  '/api/sync/status':{'enabled':True}, '/api/personal-review':self.cloud,
                  '/api/model':{'has_key':True}}

        def request(profile, path, body=None):
            self.assertEqual(profile['user_id'], 'member')
            self.assertIsNone(body)
            self.assertIn(path, self.routes)
            return self.routes[path]

        self.api = mock.Mock(side_effect=request)
        use(mock.patch.object(onboarding, 'request', self.api))
        self.handoff = use(mock.patch.object(onboarding.tr, 'migrate', return_value=True))
        use(mock.patch.object(onboarding.tr, 'stop_local', side_effect=AssertionError))
        self.ops = {
            'documents':use(mock.patch.object(sync_client, 'configure_documents')),
            'backup':use(mock.patch.object(nb, 'configure_backup')),
            'bot':use(mock.patch.object(t, 'migrate')),
        }
        self.enroll = use(mock.patch.object(t, 'enroll', side_effect=AssertionError))
        use(mock.patch.object(t, 'request', self.api))
        use(mock.patch.object(t, 'ROOT', self.root))
        use(mock.patch.object(Path, 'home', return_value=self.root))
        use(mock.patch.dict(t.os.environ, LOCALAPPDATA=str(self.root)))
        use(mock.patch.object(t, 'protect', side_effect=lambda data,*a,**kw:data))
        use(mock.patch('team_portal.device_status.report', return_value=True))
        self.tasks = use(mock.patch.object(t, 'tasks'))
        self.binding = self.home/'binding.dat'
        p['token'] = 'fixture'
        self.bound = json.dumps(p).encode()
        # bind() captures its input defaults at import time. Never read a real terminal.
        bind = t.bind
        use(mock.patch.object(t, 'bind', side_effect=lambda *a,**kw:
                              bind(*a, ask=self.ask, password=self.fail, **kw)))

    def invoke(self, action='setup'):
        argv = ['team_cloud.py'] + ([] if action=='setup' else [action])
        with mock.patch.object(sys, 'argv', argv):
            t.wizard()

    def assert_no_tasks(self):
        self.tasks.assert_not_called()

    def configured(self):
        self.binding.write_bytes(self.bound)
        self.cloud.update(imported=1, enabled=True)
        self.mirror.mkdir(parents=True)
        nb.save(self.state, dict(known={}, pushed={}, repo='fixture/keep'))

    def test_setup_preserves_existing_settings_without_prompts_or_bot_lookup(self):
        self.configured()
        (self.home/'bridge-cutover.json').touch()
        before = self.state.read_bytes()
        self.invoke()
        self.assertIn('SETUP CONFIGURED', self.output.getvalue())
        self.ask.assert_not_called()
        self.assertEqual(self.state.read_bytes(), before)
        self.handoff.assert_not_called()
        self.enroll.assert_not_called()
        for op in self.ops.values():
            op.assert_not_called()

    def test_setup_only_prompts_for_handoff(self):
        self.binding.write_bytes(self.bound)
        self.ask.side_effect = ['Y']
        self.invoke()
        self.assertIn('SETUP CONFIGURED', self.output.getvalue())
        self.ask.assert_called_once()
        self.handoff.assert_called_once()
        self.assertTrue(self.state.is_file())
        for op in self.ops.values():
            op.assert_not_called()

    def test_sync_only_does_not_ask_about_other_services(self):
        self.binding.write_bytes(self.bound)
        self.ask.side_effect = ['N']
        self.invoke()
        self.assertIn('SYNC ONLY', self.output.getvalue())
        self.ask.assert_called_once()
        self.handoff.assert_not_called()
        self.assertFalse(self.state.exists())
        for op in self.ops.values():
            op.assert_not_called()

    def test_optional_commands_only_run_the_selected_action(self):
        self.configured()
        for action, selected in self.ops.items():
            with self.subTest(action=action):
                self.ask.side_effect = ['Y'] if action=='bot' else []
                self.invoke(action)
                selected.assert_called_once()
                if action=='backup':
                    selected.assert_called_with(self.mirror, self.state)
                for other, op in self.ops.items():
                    if other != action:
                        op.assert_not_called()
                selected.reset_mock()
                self.assertEqual(self.binding.read_bytes(), self.bound)
                self.assert_no_tasks()
        self.ask.assert_called_once()
        self.handoff.assert_not_called()
        self.enroll.assert_not_called()
        self.assertTrue(all(call.args[1] in ('/api/storage/health', '/api/me') for call in self.api.call_args_list))

    def test_unbound_optional_commands_cannot_create_a_binding(self):
        for action in self.ops:
            with self.subTest(action=action):
                with self.assertRaises((t.SetupError, SystemExit)) as raised:
                    self.invoke(action)
                if isinstance(raised.exception, SystemExit):
                    self.assertTrue(raised.exception.code)
                self.assertFalse(self.binding.exists())
                self.assert_no_tasks()
        self.api.assert_not_called()
        self.ask.assert_not_called()
        self.enroll.assert_not_called()
        for op in self.ops.values():
            op.assert_not_called()

    def test_bot_already_enabled_never_restarts_migration(self):
        self.configured()
        (self.home/'bridge-cutover.json').touch()
        self.routes['/api/feishu/agent'] = dict(
            enabled=True, capabilities=sorted(t.REQUIRED_TOOLS), processing_receipt=True)
        self.invoke('bot')
        self.ask.assert_not_called()
        self.ops['bot'].assert_not_called()
        self.assert_no_tasks()

    def test_bot_decline_keeps_existing_settings(self):
        self.configured()
        self.ask.side_effect = ['']
        self.invoke('bot')
        self.ask.assert_called_once()
        self.ops['bot'].assert_not_called()
        self.assert_no_tasks()
