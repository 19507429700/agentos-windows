import json, tempfile, unittest
from pathlib import Path
import collect_ai_chats as ai

class Approval(unittest.TestCase):
    def test_codex(self):
        with tempfile.TemporaryDirectory() as td:
            db=ai.open_db(Path(td)/'test.db')
            try:
                for i,src in enumerate([{'subagent':{'other':'guardian'}},{'subagent':{'thread_spawn':{}}},'cli']):
                    f=Path(td)/('chat%d.jsonl'%i)
                    rows=[dict(type='session_meta',payload=dict(source=src,id='test'+str(i)))]
                    for j,text in enumerate(['# AGENTS.md instructions for test\n<INSTRUCTIONS>\n- 默认使用中文\n</INSTRUCTIONS>', '今天怎么做实验？']):
                        rows.append(dict(type='response_item',timestamp='2026-11-23T08:00:00Z',payload=dict(type='message',role='user',id=str(j),content=[dict(type='input_text',text=text)])))
                    f.write_text(''.join(json.dumps(x)+'\n' for x in rows),'utf8')
                    with db:
                        def collect():return ai.collect_file(db,'codex',f,'2026-11-01',dict(exclude_sessions=[],exclude_cwds=[]))
                        self.assertEqual(collect(),(int(i==2),0))
                        self.assertEqual(collect(),(0,0))
            finally:db.close()

    def test_upload(self):
        from team_portal.sync_client import inventory
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/'raw'
            approval='- 11:11:11 用户：The following is the Codex agent history whose request action you are assessing.\n- 11:11:11 用户：>>> APPROVAL REQUEST START\n- 11:11:11 用户：>>> APPROVAL REQUEST END'
            for day in ('2026-12-10','2026-12-11'):
                folder=root/'ai'/day
                folder.mkdir(parents=True)
                for key,value in [('a',approval),('b',approval+'\n- 11:11:15 用户：我的真实任务'),('c','- 11:11:16 用户：我的真实任务')]:
                    (folder/('codex-'+key*16+'.md')).write_text(value,'utf8')
            for _ in range(2):
                items=inventory({'raw':root},Path(td))
                self.assertEqual(len(items),2)
                self.assertEqual({r['external_id'] for r in items},{'conversation:codex:'+v*16 for v in 'bc'})
                self.assertTrue(all(r['content'].count('我的真实任务')==2 for r in items))

    def test_no_blob_while_recycled(self):
        from team_portal.sync_client import run_locked
        from unittest.mock import patch
        import hashlib
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/'raw'
            folder=root/'ai'/'2026-12-10'
            folder.mkdir(parents=True)
            key='conversation:codex:'+'b'*16
            (folder/('codex-'+'b'*16+'.md')).write_text('- 09:00:00 用户：一条消息','utf8')
            profile=dict(roots={'raw':root},state_dir=str(Path(td)/'state'),user_id='u1',expected_instance='s',device='device000')
            blocked=[hashlib.sha256(('codex\0'+key).encode()).hexdigest()]
            calls=[]
            def send(profile,path,*args):
                calls.append(path)
                return {'/api/resources':[],'/api/storage/health':{'mode':'cloud','instance':'s'},'/api/me':{'user':{'id':'u1'}},'/api/sync/status':{'enabled':True,'blocked':blocked},'/api/sync/blob':{'complete':True},'/api/sync/item':{'status':'inserted'},'/api/sync/complete':{}}[path]
            with patch('team_portal.sync_client.normalize_private_chats',return_value=0),patch('team_portal.sync_client.apply_rules',return_value=0):
                run_locked(profile,send)
                self.assertNotIn('/api/sync/blob',calls)
                self.assertNotIn('/api/sync/item',calls)
                blocked.clear()
                run_locked(profile,send)
                run_locked(profile,send)
                self.assertEqual(calls.count('/api/sync/item'),1)
