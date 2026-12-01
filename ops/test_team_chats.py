from datetime import datetime, timedelta
from contextlib import closing
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, ProxyHandler, build_opener

import collect_ai_chats as ai
import team_chat_server as server
import team_chat_query as client


class TeamChatTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.records=self.root/'ai_chats.db';self.config=self.root/'sharing.json'
        self.cfg={'name':'测试成员','enabled':True,'days':15,'hidden':[server.opaque('secret')]}
        server.private_json(self.config,self.cfg)
        now=datetime.now(ai.TZ)
        old=now-timedelta(days=20)
        with closing(ai.open_db(self.records)) as db, db:
            for src,sid,mid,at,text in [('grokbot','s1','1',now,'消息去重需要处理幂等键'),
                                        ('workbuddy','s2','2',now,'消息去重 写周报'),
                                        ('codex','secret','3',now,'消息去重 HIDDEN_SESSION'),
                                        ('grokbot','s1','4',old,'消息去重 TOO_OLD')]:
                db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?)',
                           (src,sid,mid,at.isoformat(),at.date().isoformat(),'user',text))
        self.http=None
    def tearDown(self):
        if self.http:
            self.http.shutdown();self.http.server_close();self.thread.join(timeout=5)
        self.tmp.cleanup()
    def start(self):
        self.http=server.ChatHTTPServer(('127.0.0.1',0),self.config,self.records)
        self.thread=threading.Thread(target=self.http.serve_forever,daemon=True);self.thread.start()
        return 'http://127.0.0.1:'+str(self.http.server_port)
    def post(self,url,body,who='aiyj061@github'):
        headers={'Content-Type':'application/json'}
        if who:headers['Tailscale-User-Login']=who
        req=Request(url+'/v1/query',json.dumps(body).encode(),headers=headers,method='POST')
        with build_opener(ProxyHandler({})).open(req,timeout=5) as r:return json.loads(r.read())

    def test_all_platforms_days_cap_and_hidden(self):
        result=server.query_records(self.records,self.cfg,{'terms':['消息去重'],'limit':20,'days':90})
        texts=' '.join(r['text'] for r in result['results'])
        self.assertIn('幂等键',texts);self.assertIn('写周报',texts)
        self.assertNotIn('HIDDEN_SESSION',texts);self.assertNotIn('TOO_OLD',texts)
        only=server.query_records(self.records,self.cfg,{'terms':['消息去重'],'platform':'workbuddy'})
        self.assertEqual([r['platform'] for r in only['results']],['workbuddy'])
    def test_validation(self):
        for body in ({'terms':['x'],'limit':1000},{'terms':['x'],'days':True},{'mode':'exec','terms':[]},
                     {'terms':['x'],'path':'../private'},{'terms':[]},{'terms':['x'],'platform':'mail'}):
            with self.assertRaises(ValueError):server.query_records(self.records,self.cfg,body)
        self.assertEqual(server.query_records(self.records,self.cfg,{'terms':['%']})['results'],[])
    def test_http_requires_tailnet_identity_and_logs_access(self):
        url=self.start()
        with patch.object(server,'ACCESS_LOG',self.root/'access.log'):
            result=self.post(url,{'mode':'recent','limit':10})
            self.assertEqual(result['owner'],'测试成员');self.assertEqual(len(result['results']),2)
            self.assertIn('aiyj061@github',(self.root/'access.log').read_text(encoding='utf-8'))
            with self.assertRaises(HTTPError) as ctx:self.post(url,{'mode':'recent'},who=None)
            self.assertEqual(ctx.exception.code,401)
            server.private_json(self.config,dict(self.cfg,enabled=False))
            with self.assertRaises(HTTPError) as ctx:self.post(url,{'mode':'recent'})
            self.assertEqual(ctx.exception.code,403)
        health=json.loads(build_opener(ProxyHandler({})).open(url+'/health',timeout=5).read())
        self.assertEqual(health['name'],'测试成员');self.assertFalse(health['sharing'])
    def test_old_pairwise_config_is_migrated(self):
        server.private_json(self.config,{'name':'旧','enabled':True,'clients':{'x':{'token_sha256':'a'}}})
        cfg=server.load_config(self.config)
        self.assertEqual(cfg['name'],'旧');self.assertFalse(cfg['enabled']);self.assertNotIn('clients',cfg)
        self.assertEqual(cfg['days'],15)
    def test_hide_and_status(self):
        import io,contextlib
        config=self.root/'admin.json'
        with patch.object(server,'STATE',self.root),patch.object(server,'CONFIG',config), \
             patch.object(server,'ACCESS_LOG',self.root/'access.log'):
            server.private_json(config,{'name':'我','enabled':True,'days':15,'hidden':[]})
            server.main(['hide',server.opaque('s2')])
            with self.assertRaises(ValueError):server.main(['hide','not-a-session'])
            out=io.StringIO()
            with contextlib.redirect_stdout(out):
                server.main(['sessions']);server.main(['status'])
            text=out.getvalue()
            self.assertIn('【不共享】workbuddy',text);self.assertIn('不共享的会话 1 个',text)
            self.assertIn('开头：消息去重 写周报',text)
            server.main(['unhide',server.opaque('s2')])
            self.assertEqual(server.read_json(config)['hidden'],[])
    def test_session_titles_strip_wrappers(self):
        self.assertEqual(server.title_of('<user_query>帮我改周报</user_query>'),'帮我改周报')
        self.assertEqual(server.title_of('<user_query>@"D:/a/b/说明.pdf" 存到飞书</user_query>'),'@说明.pdf 存到飞书')
        self.assertEqual(server.title_of('# Files mentioned by the user:\n## a.py\n## My request for Codex:\n修登录'),'修登录')
        self.assertEqual(server.title_of('The following is the Codex agent history\n...'),'')
        self.assertEqual(server.title_of('<turn_aborted>The user interrupted</turn_aborted>\n接着改'),'接着改')
        self.assertEqual(ai.clean_text('<user_query>原话</user_query>'),'原话')
        self.assertEqual(ai.clean_text('<turn_aborted>x</turn_aborted>'),'')

    def test_discovery_finds_members_and_marks_offline(self):
        import time
        url=self.start()
        devices=[(url,True,'pc1','me@github'),('https://laptop.example.ts.net',False,'laptop','aiyj@github'),
                 ('https://nobody.example.ts.net',True,'printer','x@github')]
        probe_real=client.probe
        with patch.object(client,'CACHE',self.root/'members.json'), \
             patch.object(client,'tailnet_devices',return_value=devices), \
             patch.object(client,'probe',side_effect=lambda u,timeout=4:probe_real(u) if u==url else None):
            ms=client.members(refresh=True)
            self.assertEqual(list(ms),['测试成员']);self.assertTrue(ms['测试成员']['online'])
            self.assertEqual(client.find('测试')[0],'测试成员')
            # 之前见过的人离线了：仍列出，并标明离线
            client.private_json(client.CACHE,{'at':0,'members':{'阿毅':{'url':'https://laptop.example.ts.net','online':True}}})
            ms=client.members(refresh=True)
            self.assertFalse(ms['阿毅']['online'])
            with self.assertRaises(ValueError):client.find('不存在的人')
            with self.assertRaisesRegex(ValueError,'不在线'):client.main(['阿毅','--recent'])
            # 语音输入写错一个字：按最接近的人查
            client.private_json(client.CACHE,{'at':time.time(),'members':{'黄佳旭':{'url':'u'},'胡赛全':{'url':'v'}}})
            self.assertEqual(client.find('黄家旭')[0],'黄佳旭')
            self.assertEqual(client.named({},'黄佳旭','黄家旭')['name_note'][:9],'你写的是「黄家旭」')
            with self.assertRaises(ValueError):client.find('王家明')

    def test_sharing_off_is_not_reported_as_offline(self):
        # off 会停掉服务：电脑仍在团队网络里在线，但不应答，要说「关掉了共享」而不是「不在线」
        from urllib.error import URLError
        off='https://off.example.ts.net'
        with patch.object(client,'CACHE',self.root/'members.json'), \
             patch.object(client,'tailnet_devices',return_value=[(off,True,'pc','x@github')]), \
             patch.object(client,'probe',return_value=None), \
             patch.object(client,'fetch',side_effect=URLError('refused')) as fetch:
            client.private_json(client.CACHE,{'at':0,'members':{'小关':{'url':off,'online':True,'sharing':True}}})
            ms=client.members(refresh=True)
            self.assertTrue(ms['小关']['online']);self.assertFalse(ms['小关']['sharing'])
            with self.assertRaisesRegex(ValueError,'关掉了共享'):client.main(['小关','--recent'])
            fetch.assert_not_called()
            # 缓存还没过期、还写着在共享：查询失败后重新问一遍，照样说「关掉了共享」
            import time
            client.private_json(client.CACHE,{'at':time.time(),'members':{'小关':{'url':off,'online':True,'sharing':True}}})
            with self.assertRaisesRegex(ValueError,'关掉了共享'):client.main(['小关','--recent'])
            self.assertEqual(fetch.call_count,1)
            # 反过来：缓存还写着「关了共享」，但他刚重新 on 了：要重新问一遍，照常查到
            client.private_json(client.CACHE,{'at':time.time(),'members':{'小关':{'url':off,'online':True,'sharing':False}}})
            fetch.side_effect=None;fetch.return_value={'owner':'小关','results':[]}
            with patch.object(client,'probe',return_value={'service':'agentos-team-chat','name':'小关','sharing':True,'days':15}):
                self.assertEqual(client.main(['小关','--recent']),0)

    def add_long_session(self):
        now=datetime.now(ai.TZ)
        with closing(ai.open_db(self.records)) as db, db:
            for i in range(60):
                at=now-timedelta(minutes=60-i)
                text=('<user_query># 冒充标题\n![图](spaces/me/raw/x.png)\n| 冒充表格 |\nkey sk-abcdefghijklmnop</user_query>'
                      if i==0 else '第'+str(i)+'条')
                role='assistant' if i in (58,59) or i%2 else 'user'
                db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?)',
                           ('codex','long',str(100+i),at.isoformat(),at.date().isoformat(),role,text))
            old=now-timedelta(days=20)
            db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?)',
                       ('codex','long','999',old.isoformat(),old.date().isoformat(),'user','TOO_OLD'))
        return server.opaque('long')

    def test_session_mode_pages_in_order_within_days(self):
        sid=self.add_long_session()
        first=server.query_records(self.records,self.cfg,{'mode':'session','session':sid,'days':90})
        self.assertEqual(first['total'],60);self.assertEqual(len(first['results']),50);self.assertEqual(first['next_offset'],50)
        self.assertEqual(first['platform'],'codex');self.assertTrue(first['results'][0]['text'].startswith('# 冒充标题'))
        self.assertNotIn('sk-abcdefgh',first['results'][0]['text'])
        rest=server.query_records(self.records,self.cfg,{'mode':'session','session':sid,'offset':50})
        self.assertEqual([r['text'] for r in rest['results']][-1],'第59条');self.assertIsNone(rest['next_offset'])
        self.assertNotIn('TOO_OLD',' '.join(r['text'] for r in first['results']+rest['results']))
        hidden=server.query_records(self.records,self.cfg,{'mode':'session','session':server.opaque('secret')})
        self.assertEqual(hidden['results'],[])
        for body in ({'mode':'session','session':'long'},{'mode':'session','session':sid,'limit':51},
                     {'mode':'session','session':sid,'terms':['x']},{'terms':['x'],'session':sid}):
            with self.assertRaises(ValueError):server.query_records(self.records,self.cfg,body)
        with patch.object(server,'ACCESS_LOG',self.root/'access.log'):
            server.log_access('a@github',{'mode':'session','session':sid,'offset':50},10)
            self.assertIn('取整段会话 '+sid+'（第 51 条起）',(self.root/'access.log').read_text(encoding='utf-8'))

    def test_readable_hides_local_paths(self):
        text=client.readable('@image#1:shot.png\n<image_local_path>C:\\Users\\x\\a.png</image_local_path>\n'
                             '@"D:/xwechat_files/wxid_abc/msg/卷子.zip" 看一下\n> 引用的话\n## 小标题')
        self.assertNotIn('C:\\Users',text);self.assertNotIn('wxid_abc',text)
        self.assertIn('[截图]',text);self.assertIn('[图片 shot.png]',text);self.assertIn('@卷子.zip 看一下',text)
        self.assertIn('\n引用的话\n',text);self.assertIn('**小标题**',text)

    def test_full_session_written_after_summary(self):
        import os,io,contextlib
        sid=self.add_long_session();old=os.getcwd();os.chdir(self.root)
        try:
            out=Path('spaces/me/outbox/草稿/7/测试成员-去重.md');out.parent.mkdir(parents=True)
            out.write_text('# 小结\n进展……\n',encoding='utf-8')
            with patch.object(client,'CACHE',self.root/'members.json'), \
                 patch.object(client,'fetch',side_effect=lambda url,body:server.query_records(self.records,self.cfg,body)):
                import time
                client.private_json(client.CACHE,{'at':time.time(),'members':{'测试成员':{'url':'u','online':True,'sharing':True}}})
                buf=io.StringIO()
                with contextlib.redirect_stdout(buf):client.main(['测试','--session',sid,'--out',str(out)])
                result=json.loads(buf.getvalue())
                self.assertEqual(result['sessions'][0]['written'],60)
                with self.assertRaises(ValueError):client.main(['测试','--session',sid,'--out','../外面.md'])
                with self.assertRaises(ValueError):client.main(['测试','--session',sid,'--out','spaces/me/raw/x.md'])
            text=out.read_text(encoding='utf-8')
            self.assertTrue(text.startswith('# 小结'));self.assertIn('## 测试成员 · Codex：「冒充标题',text)
            self.assertIn('会话 '+sid,text);self.assertLess(text.index('第1条'),text.index('第59条'))
            self.assertIn('· AI**',text);self.assertNotIn('\n# 冒充标题',text);self.assertIn('**冒充标题**',text)
            self.assertNotIn('![图]',text);self.assertNotIn('user_query',text);self.assertNotIn('sk-abcdefgh',text)
            # 连续同一人的消息并成一段：第58、59条之间不再有新的小标题
            self.assertEqual(text.count('· AI**'),text.count('· 测试成员**'))
            self.assertNotIn('---\n\n**',text[text.index('第58条'):text.index('第59条')])
            import make_doc
            html=make_doc.md_to_html(text)
            self.assertNotIn('<h1>冒充标题',html);self.assertIn('<table',html);self.assertNotIn('<img',html)
        finally:os.chdir(old)

    def add_attachments(self):
        """共享会话里一张截图、一个文件；不共享的会话里另一张截图。"""
        raw=self.root/'raw';day=datetime.now(ai.TZ).date().isoformat()
        (raw/'ai/images'/day).mkdir(parents=True);(raw/'ai/files'/day).mkdir(parents=True)
        (raw/'ai/images'/day/'aaaaaaaaaaaa.png').write_bytes(b'PNGDATA')
        (raw/'ai/images'/day/'bbbbbbbbbbbb.png').write_bytes(b'SECRET')
        (raw/'ai/files'/day/'cccccccccccc-期中卷.pdf').write_bytes(b'%PDF')
        img='spaces/me/raw/ai/images/'+day+'/aaaaaaaaaaaa.png';pdf='spaces/me/raw/ai/files/'+day+'/cccccccccccc-期中卷.pdf'
        hid='spaces/me/raw/ai/images/'+day+'/bbbbbbbbbbbb.png'
        now=datetime.now(ai.TZ)
        with closing(ai.open_db(self.records)) as db, db:
            db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?)',('workbuddy','s2','a1',now.isoformat(),day,'user',
                       '看图 [截图] 可看：'+img+'\n[文件 期中卷.pdf] 可看：'+pdf))
            db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?)',('codex','secret','a2',now.isoformat(),day,'user','[截图] 可看：'+hid))
        return raw,img,pdf,hid

    def test_attachment_only_within_sharing(self):
        import base64
        raw,img,pdf,hid=self.add_attachments()
        with patch.object(server.collect_ai_chats,'RAW',raw):
            r=server.query_records(self.records,self.cfg,{'mode':'attachment','path':img})
            self.assertEqual(base64.b64decode(r['data']),b'PNGDATA')
            self.assertEqual(base64.b64decode(server.query_records(self.records,self.cfg,{'mode':'attachment','path':pdf})['data']),b'%PDF')
            for bad in (hid,'spaces/me/raw/ai/images/2026-01-01/../../../x.png','spaces/me/raw/wechat/a.png',
                        img.replace('aaaa','dddd')):
                with self.assertRaises(ValueError):server.query_records(self.records,self.cfg,{'mode':'attachment','path':bad})
            # 原件被删了：说不在了，不报错崩溃
            (raw/img[len('spaces/me/raw/'):]).unlink()
            with self.assertRaises(ValueError):server.query_records(self.records,self.cfg,{'mode':'attachment','path':img})

    def test_attachment_requires_current_sharing_date(self):
        raw,img,pdf,hid=self.add_attachments()
        now=datetime.now(ai.TZ)
        future=now+timedelta(days=1)
        oldest=now-timedelta(days=self.cfg['days']-1)
        with closing(ai.open_db(self.records)) as db, db:
            db.execute("DELETE FROM messages WHERE id='a1'")
            db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?)',
                       ('workbuddy','s2','future',future.isoformat(),future.date().isoformat(),'user',img))
        with patch.object(server.collect_ai_chats,'RAW',raw):
            # Even an existing file is unavailable when only a future message references it.
            with self.assertRaisesRegex(ValueError,'不在共享范围内'):
                server.query_records(self.records,self.cfg,{'mode':'attachment','path':img})
            # The inclusive lower boundary authorizes the same file independently.
            with closing(ai.open_db(self.records)) as db, db:
                db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?)',
                           ('workbuddy','s2','boundary',oldest.isoformat(),oldest.date().isoformat(),'user',img))
            self.assertEqual(server.query_records(self.records,self.cfg,{'mode':'attachment','path':img})['size'],7)
            # One day older no longer authorizes it; the future reference must not rescue it.
            older=oldest-timedelta(days=1)
            with closing(ai.open_db(self.records)) as db, db:
                db.execute("UPDATE messages SET at=?,day=? WHERE id='boundary'",
                           (older.isoformat(),older.date().isoformat()))
            with self.assertRaisesRegex(ValueError,'不在共享范围内'):
                server.query_records(self.records,self.cfg,{'mode':'attachment','path':img})
            # Today is included. Hiding its session revokes access to the attachment too.
            with closing(ai.open_db(self.records)) as db, db:
                db.execute("UPDATE messages SET at=?,day=? WHERE id='boundary'",(now.isoformat(),now.date().isoformat()))
            self.assertEqual(server.query_records(self.records,self.cfg,{'mode':'attachment','path':img})['size'],7)
            with self.assertRaisesRegex(ValueError,'不在共享范围内'):
                server.query_records(self.records,dict(self.cfg,hidden=[server.opaque('s2')]),
                                     {'mode':'attachment','path':img})

    def test_fetch_files_preserves_same_name_and_existing_files(self):
        import base64,os
        old=os.getcwd();os.chdir(self.root)
        try:
            folder=Path('spaces/me/outbox/9');folder.mkdir(parents=True)
            (folder/'report.pdf').write_bytes(b'PREEXISTING')
            prefix='spaces/me/raw/ai/files/'+datetime.now(ai.TZ).date().isoformat()+'/'
            paths=[prefix+'aaaaaaaaaaaa-report.pdf',prefix+'bbbbbbbbbbbb-report.pdf']
            contents=[b'FIRST_VERSION',b'SECOND_VERSION',b'REPEATED_REQUEST']
            with patch.object(client,'ask',side_effect=[{'data':base64.b64encode(x).decode()} for x in contents]):
                result=client.fetch_files('测试成员',{},paths,str(folder),15)
                repeated=client.fetch_files('测试成员',{},paths[:1],str(folder),15)
            files=result['files']+repeated['files']
            destinations=[Path(f['saved']) for f in files]
            self.assertEqual(len(set(destinations)),3)
            self.assertEqual([p.read_bytes() for p in destinations],contents)
            self.assertEqual((folder/'report.pdf').read_bytes(),b'PREEXISTING')
            self.assertEqual(len(list(folder.glob('*.pdf'))),4)
            self.assertEqual([f['size'] for f in files],[len(x) for x in contents])
        finally:os.chdir(old)

    def test_full_session_embeds_images_files_on_request(self):
        import os,io,contextlib,time
        raw,img,pdf,hid=self.add_attachments();old=os.getcwd();os.chdir(self.root)
        try:
            out=Path('spaces/me/outbox/草稿/9/测试成员-周报.md');out.parent.mkdir(parents=True)
            with patch.object(client,'CACHE',self.root/'members.json'),patch.object(server.collect_ai_chats,'RAW',raw), \
                 patch.object(client,'fetch',side_effect=lambda url,body:server.query_records(self.records,self.cfg,body)):
                client.private_json(client.CACHE,{'at':time.time(),'members':{'测试成员':{'url':'u','online':True,'sharing':True}}})
                buf=io.StringIO()
                with contextlib.redirect_stdout(buf):client.main(['测试','--session',server.opaque('s2'),'--out',str(out)])
                result=json.loads(buf.getvalue())
                self.assertEqual(result['attachments']['images'],1);self.assertEqual(result['attachments']['files_named'],1)
                text=out.read_text(encoding='utf-8')
                self.assertIn('![截图](spaces/me/outbox/草稿/9/测试成员-周报-图片/aaaaaaaaaaaa.png)',text)
                self.assertIn('[文件 期中卷.pdf]（原文件没随文档发送，要的话在飞书里说一声）',text)
                self.assertNotIn('spaces/me/raw/',text)
                self.assertFalse(Path('spaces/me/outbox/9').exists())  # 文件不自动发
                self.assertEqual(Path('spaces/me/outbox/草稿/9/测试成员-周报-图片/aaaaaaaaaaaa.png').read_bytes(),b'PNGDATA')
                # 用户在飞书里点名要原件：--file 取到任务文件夹
                buf=io.StringIO()
                other=pdf.replace('cccccccccccc-期中卷','dddddddddddd-别人')
                with contextlib.redirect_stdout(buf):client.main(['测试','--file',pdf,other,'--to','spaces/me/outbox/9/'])
                files=json.loads(buf.getvalue())['files']
                self.assertEqual(Path('spaces/me/outbox/9/期中卷.pdf').read_bytes(),b'%PDF')
                self.assertIn('error',files[1])  # 共享范围内没提到过的原件不给
                for bad in (['--file',img,'--to','spaces/me/outbox/9/'],['--file',pdf,'--to','spaces/me/outbox/草稿/9/'],
                            ['--file',pdf,'--to','../x/'],['--file',pdf]):
                    with self.assertRaises(ValueError):client.main(['测试']+bad)
        finally:os.chdir(old)
        # 对方还是旧版、取不到原件：只写占位，不报错
        self.assertEqual(client.topic_of('[截图] 可看：'+img+'\n帮我看看这张图'),'帮我看看这张图')
        self.assertEqual(client.topic_of('[截图]（电脑上已找不到，没存）'),'')
        self.assertEqual(client.ATTACH_MARK.sub(lambda m:'['+m.group(1)+']','x [截图] 可看：'+img),'x [截图]')

    def test_bot_rules_allow_only_the_query_command(self):
        repo=Path(__file__).resolve().parent.parent
        win=(repo/'ops/windows/install.ps1').is_file()  # 同一份测试，Windows 版和 Mac 版仓库都用
        py='python' if win else 'python3'
        cfg=json.loads((repo/'.claude/settings.json').read_text(encoding='utf-8-sig'))
        allow=cfg['permissions']['allow']
        self.assertIn('Bash('+py+' ops/team_chat_query.py *)',allow)
        self.assertFalse(any('team_chat_server' in rule for rule in allow))
        self.assertIn('Read(~/.agentos/**)',cfg['permissions']['deny'])
        rules=(repo/'CLAUDE.md').read_text(encoding='utf-8-sig')
        self.assertIn(py+' ops/team_chat_query.py --members',rules)
        self.assertIn(py+' ops/team_chat_query.py 张三 --session',rules)
        self.assertIn(py+' ops/team_chat_query.py 张三 --file',rules)
        if win:
            self.assertIn('AgentOS-TeamChat',(repo/'ops/windows/install.ps1').read_text(encoding='utf-8-sig'))
        else:
            for name in ('team-chat','collect-ai'):
                plist=(repo/'ops/launchd'/('com.agentos.'+name+'.plist')).read_text(encoding='utf-8')
                self.assertIn('__REPO__/ops/',plist)
            sh=(repo/'ops/install-collectors.sh').read_text(encoding='utf-8')
            self.assertIn('install_job collect-ai',sh);self.assertIn('install_job team-chat',sh)

    def test_mac_background_job_is_written_and_removed(self):
        ops=Path(__file__).resolve().parent
        if not (ops/'launchd').is_dir():self.skipTest('Windows 版仓库没有 launchd 模板')
        plist=self.root/'Library/LaunchAgents/com.agentos.team-chat.plist'
        with patch.object(server,'IS_MAC',True),patch.object(server,'STATE',self.root), \
             patch.object(server.Path,'home',return_value=self.root), \
             patch.object(server.subprocess,'run') as run:
            run.return_value.returncode=1;run.return_value.stderr='boom';run.return_value.stdout=''
            with self.assertRaises(ValueError):server.start_background()  # bootstrap 失败要报出来
            run.return_value.returncode=0
            server.start_background()
            text=plist.read_text(encoding='utf-8')
            self.assertNotIn('__HOME__',text);self.assertIn(str(ops/'team_chat_server.py'),text)
            self.assertIn(['launchctl','bootstrap','gui/%d'%server.os.getuid(),str(plist)],[c.args[0] for c in run.call_args_list])
            server.stop_background()
            self.assertFalse(plist.exists())


if __name__=='__main__':unittest.main()
