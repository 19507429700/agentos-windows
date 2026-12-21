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
            approval='- 11:11:11 用户：The following is the Codex agent history\n- 11:11:11 用户：>>> APPROVAL REQUEST START'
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
