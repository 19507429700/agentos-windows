"""Offline Windows/macOS sync protocol exercise. No real home, network or account."""
import base64
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zlib
from team_portal import sync_client as sc


class ClientDelta(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        env=patch.dict(os.environ,CODEX_HOME=str(root/'codex'),AGENTOS_STATE_DIR=str(root/'fake'))
        env.start()
        self.addCleanup(env.stop)
        raw=root/'raw'
        self.file=raw/'ai'/'2026-12-02'/'codex-abcdef1234567890.md'
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(b'\xef\xbb\xbf'+('- 12:00:00 用户：已保存\r\n'+'abcdef\n'*310000).encode())
        self.profile=dict(expected_instance='test',user_id='alice',device='test-client-001',
                          roots={'raw':str(raw)},state_dir=str(root/'state'),sources=['ai'])
        self.data=b''
        self.partial=b''
        self.versions={}
        self.offsets=[]
        self.commits=0
        self.verified=False
        self.drop=True
        self.blocked=[]

    def send(self,p,path,b=None):
        if path=='/api/storage/health':return dict(mode='cloud',instance='test')
        if path=='/api/me':return {'user':{'id':'alice'}}
        if path=='/api/sync/status':
            self.verified=True
            return dict(enabled=True,transcripts=dict(self.versions),blocked=self.blocked)
        if path=='/api/sync/blob':
            self.assertTrue(b['transcript'])
            if b['data']:
                self.offsets.append(b['offset'])
                self.assertEqual(b['offset'],len(self.partial))
                self.partial+=zlib.decompress(base64.b64decode(b['data']))
                if self.drop:
                    self.drop=False
                    raise ConnectionError('offline')
            return dict(offset=len(self.partial))
        if path=='/api/sync/item':
            arc=b['archive']
            self.assertTrue(arc['parts'][0][2])
            delta=zlib.decompress(base64.b64decode(arc['inline'])) if 'inline' in arc else self.partial
            self.partial=b''
            self.assertEqual(hashlib.sha256(delta).hexdigest(),arc['sha256'])
            self.assertEqual(arc['prefix'],len(self.data))
            self.data+=delta
            self.assertEqual(hashlib.sha256(self.data).hexdigest(),arc['fp'])
            self.commits+=1
            self.verified=False
            self.versions[sc.sync_key(b)]=dict(revision=self.commits,fp=arc['fp'],size=len(self.data),file=True)
            return dict(id='chat',status='inserted' if self.commits==1 else 'updated')
        if path in ('/api/resources','/api/rules'):return []
        if path=='/api/sync/complete':
            self.assertTrue(self.verified)
            return {'ok':True}
        raise AssertionError(path)

    def test_resume_and_append(self):
        self.assertEqual(sc.run(self.profile,self.send,dry_run=True)['failed'],0)
        self.assertEqual(sc.run(self.profile,self.send)['failed'],1)
        self.assertEqual(len(self.partial),sc.CHAT_BLOCK)
        self.assertEqual(sc.run(self.profile,self.send)['uploaded'],1)
        self.assertEqual(self.offsets.count(0),1)
        self.assertGreater(len(self.data.decode()),2*1024*1024)
        self.assertEqual(sc.run(self.profile,self.send)['uploaded'],0)
        before=len(self.data)
        more='- 12:00:01 用户：继续\r\n'.encode()
        with self.file.open('ab') as f:f.write(more)
        self.assertEqual(sc.run(self.profile,self.send)['uploaded'],1)
        self.assertEqual(self.data[before:],more)
        self.assertEqual(self.commits,2)
        self.blocked=list(self.versions)
        with self.file.open('ab') as f:f.write(more)
        self.assertEqual(sc.run(self.profile,self.send)['uploaded'],0)
        self.assertEqual(self.commits,2)

    def test_old_server_limit_does_not_mark_complete(self):
        def legacy(p,path,b=None):
            if path=='/api/sync/status':return {'enabled':True}
            self.assertNotEqual(path,'/api/sync/complete')
            return self.send(p,path,b)
        self.assertEqual(sc.run(self.profile,legacy)['failed'],1)
        self.assertEqual(self.commits,0)
