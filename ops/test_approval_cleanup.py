import hashlib,sqlite3,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from team_portal.approval_cleanup import signature,cleanup
from team_portal.sync_client import approval_log

class LocalReviewTest(unittest.TestCase):
    def test_quarantine(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);raw=root/'me/raw';state=root/'state';cache=state/'cache';dest=root/'private'
            cache.mkdir(parents=True)
            db=sqlite3.connect(state/'ai_chats.db')
            self.addCleanup(db.close)
            db.execute('create table messages(src,session,id,at,day,role,text)')
            db.execute('create table dirty(src,session)')
            blocked=set()
            for sid in ['auto','keep','mixed','changed']:
                key=hashlib.sha256(sid.encode()).hexdigest()[:16]
                if sid!='keep':blocked.add(signature(key))
                text='The following is the Codex agent history whose request action you are assessing.\n>>> APPROVAL REQUEST START\n>>> APPROVAL REQUEST END'
                if sid=='mixed':text+='\n我的正常提问'
                db.execute('insert into messages values(?,?,?,?,?,?,?)',('codex',sid,1,'2026-10-11T10:11:12','2026-10-11','user',text))
                f=raw/'ai/2026-10-11'/('codex-'+key+'.md')
                f.parent.mkdir(exist_ok=True,parents=True)
                f.write_text('\n'*7+'\n'.join('- 10:11:12 用户：'+l for l in text.splitlines()),encoding='utf8')
                with zipfile.ZipFile(cache/(hashlib.sha256(('conversation:codex:'+key).encode()).hexdigest()+'.zip'),'w') as z:z.write(f,f.relative_to(raw).as_posix())
                if sid=='changed':f.write_text('new',encoding='utf8')
            db.commit()
            def run():return cleanup(raw,state,cache,blocked,approval_log,dest)
            with patch.object(Path,'unlink',side_effect=OSError('locked')):
                with self.assertRaises(OSError):run()
            self.assertEqual(db.execute('select count(*) from messages').fetchone()[0],4)
            self.assertEqual(run(),1)
            self.assertEqual(run(),0)
            self.assertEqual({r[0] for r in db.execute('select session from messages')},{'keep','mixed','changed'})
            self.assertEqual(len(list(cache.glob('*.zip'))),3)
            db.close()
    def test_preview_apply_retry(self):
        from team_portal.sync_client import run_locked,inventory
        import os
        with tempfile.TemporaryDirectory() as td:
            state=Path(td)/'state'
            state.mkdir()
            raw=Path(td)/'me/raw'
            profile=dict(state_dir=str(state),roots={'raw':str(raw)},user_id='alice',device='device001',expected_instance='test')
            sid='auto'
            key=hashlib.sha256(sid.encode()).hexdigest()[:16]
            db=sqlite3.connect(state/'ai_chats.db')
            db.execute('create table messages(src,session,id,at,day,role,text)')
            db.execute('create table dirty(src,session)')
            text='The following is the Codex agent history whose request action you are assessing.\n>>> APPROVAL REQUEST START\n>>> APPROVAL REQUEST END'
            db.execute('insert into messages values(?,?,?,?,?,?,?)',('codex',sid,1,'2026-10-11T10:11:12','2026-10-11','user',text))
            db.commit();db.close()
            f=raw/'ai/2026-10-11'/('codex-'+key+'.md')
            f.parent.mkdir(exist_ok=True,parents=True)
            f.write_text('\n'*7+'\n'.join('- 10:11:12 用户：'+l for l in text.splitlines()),encoding='utf8')
            cache=state/'conversation-cache'
            inventory(profile['roots'],cache)
            sha=hashlib.sha256(next(cache.glob('*.zip')).read_bytes()).hexdigest()
            approvals={signature(key):'bad'}
            reports=[]
            def send(profile,path,*args):
                if path=='/api/sync/complete':reports.append(args[0])
                return {'/api/storage/health':dict(mode='cloud',instance='test'),'/api/me':{'user':dict(id='alice')},'/api/sync/status':dict(enabled=True,blocked=[signature(key)],approval_archives=approvals),'/api/resources':[],'/api/rules':[],'/api/sync/complete':{}}[path]
            with patch.dict(os.environ,{'AGENTOS_STATE_DIR':str(state)}):
                from team_portal.device_round import reconcile
                from team_portal.sync_client import approval_log
                approvals[signature(key)]=sha
                ctx={'info':{}}
                task=dict(state='preview',job='a'*32)
                reconcile(profile,approvals,approval_log,task,ctx)
                self.assertTrue(f.exists())
                self.assertEqual(ctx['ack']['n'],1)
                task=dict(ctx['ack'],state='apply')
                reconcile(profile,approvals,approval_log,dict(task,n=2),ctx)
                self.assertTrue(f.exists())
                self.assertEqual(ctx['ack']['state'],'changed')
                for _ in range(2):
                    reconcile(profile,approvals,approval_log,task,ctx)
                    self.assertEqual(ctx['ack']['state'],'done')
                self.assertFalse(f.exists())
                self.assertEqual(len(list((state/'approval-recovery').glob('*.zip'))),1)

    def test_enrolled_device(self):
        from team_portal.sync_client import run_locked,inventory
        import os
        with tempfile.TemporaryDirectory() as td:
            state=Path(td)/'state'
            state.mkdir()
            raw=Path(td)/'me/raw'
            profile=dict(state_dir=str(state),roots={'raw':str(raw)},user_id='alice',device='device001',expected_instance='test')
            sid='auto'
            key=hashlib.sha256(sid.encode()).hexdigest()[:16]
            db=sqlite3.connect(state/'ai_chats.db')
            db.execute('create table messages(src,session,id,at,day,role,text)')
            db.execute('create table dirty(src,session)')
            text='The following is the Codex agent history whose request action you are assessing.\n>>> APPROVAL REQUEST START\n>>> APPROVAL REQUEST END'
            db.execute('insert into messages values(?,?,?,?,?,?,?)',('codex',sid,1,'2026-10-11T10:11:12','2026-10-11','user',text))
            db.commit();db.close()
            f=raw/'ai/2026-10-11'/('codex-'+key+'.md')
            f.parent.mkdir(exist_ok=True,parents=True)
            f.write_text('\n'*7+'\n'.join('- 10:11:12 用户：'+l for l in text.splitlines()),encoding='utf8')
            cache=state/'conversation-cache'
            inventory(profile['roots'],cache)
            sha=hashlib.sha256(next(cache.glob('*.zip')).read_bytes()).hexdigest()
            approvals={signature(key):'bad'}
            reports=[]
            def send(profile,path,*args):
                if path=='/api/sync/complete':reports.append(args[0])
                return {'/api/storage/health':dict(mode='cloud',instance='test'),'/api/me':{'user':dict(id='alice')},'/api/sync/status':dict(enabled=True,blocked=[signature(key)],approval_archives=approvals),'/api/resources':[],'/api/rules':[],'/api/sync/complete':{}}[path]
            with patch.dict(os.environ,{'AGENTOS_STATE_DIR':str(state)}):
                run_locked(profile,send)
                self.assertTrue(f.exists())
                self.assertEqual(reports[-1]['approval_cleanup']['remaining'],1)
                approvals[signature(key)]=sha
                run_locked(profile,send)
                self.assertFalse(f.exists())
                self.assertEqual(reports[-1]['approval_cleanup']['removed'],1)
                run_locked(profile,send)
                self.assertEqual(reports[-1]['approval_cleanup'],dict(removed=0,remaining=0))
                self.assertEqual(len(list((state/'approval-recovery').glob('*.zip'))),1)
