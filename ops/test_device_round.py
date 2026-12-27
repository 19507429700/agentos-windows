import tempfile,sys,os,unittest,json
from pathlib import Path
from unittest.mock import patch
from team_portal import sync_client as sc,notebook_mirror as nb,device_round as dr
class DeviceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.raw=self.base/'spaces/me/raw'
        self.ai=self.raw/'ai/2026-12-01'
        self.ai.mkdir(parents=True)
        self.p=dict(state_dir=str(self.base/'state'),roots={'raw':str(self.raw)},sources=['ai'],user_id='test',expected_instance='example',device='win_'+'e'*24)
        patcher=patch.dict(os.environ,{'AGENTOS_STATE_DIR':str(self.base/'local'),'CODEX_HOME':str(self.base/'codex')})
        patcher.start();self.addCleanup(patcher.stop)
        self.receipts=[]
        self.items=[]
        self.fail=False
    def send(self,p,path,body=None):
        if path=='/api/sync/round':
            self.receipts.append(body)
            return {}
        if path=='/api/sync/item':
            if self.fail:raise RuntimeError('HTTP 400')
            self.items.append(body['external_id'])
            return dict(status='inserted')
        return {'/api/storage/health':dict(mode='cloud',instance='example'),'/api/me':dict(user=dict(id='test')),
            '/api/sync/status':dict(enabled=True,fleet=dict(keys=[],jobs={}),blocked=[],approval_archives={}),
            '/api/sync/blob':dict(complete=True),'/api/resources':[],'/api/rules':[],'/api/sync/complete':{}}[path]
    def test_sync(self):
        for src in ['codex','workbuddy','claude','grokbot','zcode','antigravity']:
            (self.ai/(src+'-0123456789abcdef.md')).write_text('- 20:14:00 用户：同一句测试问题\n','utf8')
        self.fail=True
        self.assertEqual(sc.run(self.p,self.send)['failed'],6)
        self.assertEqual(self.receipts[-1]['result'],'failed')
        self.fail=False
        self.assertEqual(sc.run(self.p,self.send)['uploaded'],6)
        self.assertEqual(sc.run(self.p,self.send)['uploaded'],0)
        with (self.ai/'codex-0123456789abcdef.md').open('a',encoding='utf8') as f:f.write('- 20:15:00 用户：追问\n')
        self.assertEqual(sc.run(self.p,self.send)['uploaded'],1)
        self.assertEqual(len(set(self.items)),6)
        self.assertNotIn('测试问题',str(self.receipts))
        self.assertEqual(self.receipts[-1]['info']['sources']['claude'],1)
    def test_mirror(self):
        root=nb.home(self.p)
        root.mkdir(parents=True)
        nb.save(root/'state.json',dict(known={},pushed={}))
        pages={'profile.md':'个人','people/A.md':'人物','projects/B.md':'项目','daily/2026-12-01.md':'复盘'}
        calls=[]
        def send(p,path,body=None):
            if not body:return dict(updated=1,count=len(pages))
            calls.append(1)
            keys=[k for k in pages if k not in body['known']]
            return dict(files={k:pages[k] for k in keys[:2]},more=len(keys)>2)
        for i in range(2):
            info={}
            nb.cycle(self.p,send,info)
            self.assertEqual(info,dict(mirror='ok',pages=4,backup='off'))
        self.assertEqual(len(calls),2)
        f=root/'kb/profile.md'
        f.write_text('edit','utf8')
        nb.cycle(self.p,send,info)
        self.assertEqual(info['mirror'],'conflict')
        self.assertEqual(f.read_text('utf8'),'edit')
    def test_exports(self):
        import collect_ai_chats as ai
        for src in ('antigravity','zcode'):
            event=dict(sessionId='stable',id='msg',timestamp='2026-12-01T12:31:00Z',role='user',content='hello')
            self.assertEqual(ai.parse_event(src,event,'other')['session'],'stable')
            self.assertIsNone(ai.parse_event(src,dict(event,role='tool'),'other'))
            self.assertIsNone(ai.parse_event(src,dict(event,id=None),'other'))
    def test_native_binding(self):
        if sys.platform=='win32' and (Path(__file__).parent/'windows/team_cloud.py').exists():
            sys.path.insert(0,str(Path(__file__).parent/'windows'))
            import team_cloud as t
            for role in ['admin','member','visitor']:
                home=self.base/role
                home.mkdir()
                profile=dict(self.p,token='dummy')
                with patch.object(t,'enroll',return_value=profile),patch.object(t,'request',side_effect=[{'instance':'example'},{'user':dict(id='test',role=role)}]*2):
                    if role=='visitor':
                        with self.assertRaises(t.SetupError):t.bind(self.base,home,lambda x:'test',lambda x:'fake')
                    else:
                        self.assertEqual(t.bind(self.base,home,lambda x:'test',lambda x:'fake')['user_id'],'test')
                        self.assertEqual(t.bind(self.base,home)['device'],self.p['device'])
        elif sys.platform=='darwin':
            from team_portal import mac
            with patch.multiple(mac,RAW=self.raw,LEGACY=self.base/'legacy'):
                self.assertEqual(mac.archive(),self.raw)
                self.assertEqual(mac.archive({}),self.base/'legacy')
                self.assertEqual(mac.archive(dict(archive=str(self.raw))),self.raw)
                self.assertFalse(mac.loaded('com.agentos.nonexistent-fixture'))
    def test_archive_failure_reaches_owner(self):
        self.p['_bound_archive']=True
        self.p['roots']['raw']=str(self.base/'missing/spaces/me/raw')
        with self.assertRaises(ValueError):sc.run(self.p,self.send)
        self.assertEqual(self.receipts[-1]['info']['reason'],'archive')
        self.assertFalse(self.items)
