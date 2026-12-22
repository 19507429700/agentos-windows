import json,sqlite3,tempfile,unittest
from pathlib import Path
from contextlib import closing
import collect_ai_chats as ai
from team_portal import sync_client,dialogues

class TestContinuity(unittest.TestCase):
    def test_existing_and_new(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            raw=base/'raw'
            cfg={'exclude_cwds':[],'exclude_sessions':[]}
            log=base/'sample.jsonl'
            def append(event):
                with log.open('a',encoding='utf8') as out:out.write(json.dumps(event)+'\n')
            def turn(day,role,text):
                append(dict(timestamp='2026-12-'+day+'T08:10:11Z',type='response_item',
                            payload=dict(type='message',role=role,content=[dict(type='input_text',text=text)])))
            append(dict(type='session_meta',payload=dict(id='first')))
            turn('01','user','核对手册')
            with closing(ai.open_db(base/'db.sqlite')) as db:
                def run():
                    with db:
                        ai.collect_file(db,'codex',log,'2020-01-01',cfg)
                        ai.render_dirty(db,raw)
                    items=sync_client.inventory({'raw':str(raw)},base/'cache',['ai'])
                    return dialogues.mirror(items,base/'private')
                self.assertEqual(run()['updated'],1)
                first=next((base/'private/ai-dialogues').glob('*.md'))
                self.assertEqual(run()['updated'],0)
                turn('02','assistant','第一个回答')
                turn('03','user','继续检查')
                self.assertEqual(run()['updated'],1)
                self.assertEqual(run()['updated'],0)
                self.assertEqual(list(first.parent.glob('*.md')),[first])
                content=first.read_text('utf8')
                self.assertIn('核对手册',content.splitlines()[0])
                self.assertEqual(content.count('第一个回答'),1)
                self.assertEqual(content.count('继续检查'),1)
                log=base/'second.jsonl'
                append(dict(type='session_meta',payload=dict(id='second')))
                turn('01','user','核对手册')
                self.assertEqual(run()['total'],2)
                self.assertEqual(first.read_text('utf8'),content)
                log=base/'child.jsonl'
                append(dict(type='session_meta',payload=dict(id='child',source={'subagent':{'thread_spawn':{'parent_thread_id':'first'}}})))
                turn('02','user','核对手册')
                self.assertEqual(run()['total'],2)
