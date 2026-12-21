import io, tempfile,sys,json,subprocess
from pathlib import Path
from unittest.mock import patch
from team_portal import notebook_mirror as nb,review_transfer as tr
from team_portal.sync_client import run
if 'windows'=='mac':from team_portal.binding import enroll
else:from team_portal.member_sync import enroll
class Login:
    def open(self,req,timeout):
        path=req.full_url.split('/api/')[-1]
        if path=='token':assert json.loads(req.data)=={'scope':'personal-device'}
        return io.BytesIO(json.dumps({'storage/health':dict(service='agentos-portal',mode='cloud',https_entry=True,instance='safe',personal_device=True),'login':{'csrf':'fixture'},'me':dict(user=dict(id='sam',role='admin')),'token':{'token':'device_fake'},'logout':{}}[path]).encode())
p=enroll('sam','fixture',Login())
with tempfile.TemporaryDirectory() as tmp:
    base=Path(tmp)
    tr.STATE=base
    raw=base/'spaces/me/raw'
    (raw/'ai').mkdir(parents=True)
    p.update(state_dir=tmp,roots={'raw':str(raw)},sources=['ai'])
    root=nb.home(p)
    root.mkdir(parents=True)
    state=root/'state.json'
    nb.save(state,dict(known={},pushed={}))
    notes={'people/A.md':'hello','projects/Plan.md':'P1','profile.md':'p','daily/2026-12-22.md':'D1'}
    stamp=[1]
    actions=[]
    def send(p,path,body=None):
        actions.append(path)
        if path=='/api/personal-review':
            if not body:return dict(updated=stamp[0],count=len(notes))
            return dict(more=False,files={k:v for k,v in notes.items() if tr.digest(v)!=body['known'].get(k)})
        return {'/api/me':dict(user=dict(id='sam')),'/api/storage/health':dict(mode='cloud',instance='safe'),'/api/sync/status':dict(enabled=True),'/api/resources':[],'/api/rules':[],'/api/sync/complete':{}}[path]
    assert '4 页' in run(p,send=send)['notebook']
    assert '/api/sync/complete' in actions
    actions.clear()
    nb.cycle(p,send)
    assert len(actions)==1
    person=root/'kb/people/A.md'
    person.write_text('local','utf8')
    notes['people/A.md']='remote'
    notes['projects/Plan.md']='P2'
    stamp[0]+=1
    assert '冲突' in nb.cycle(p,send)
    assert person.read_text('utf8')=='local' and (root/'kb/projects/Plan.md').read_text('utf8')=='P2'
    assert not nb.home(dict(p,user_id='bob')).exists()
    try:nb.checked(root,'people/../../bad.md')
    except ValueError:pass
    else:raise AssertionError
    with patch.object(nb,'gh',return_value={'private':False}):
        try:nb.private('sam/public')
        except ValueError:pass
        else:raise AssertionError
    person.rename(base/'saved.md')
    data=json.loads(state.read_text('utf8'))
    data.update(repo='sam/private',repo_id=3)
    nb.save(state,data)
    with patch.object(nb,'private',return_value=3),patch.object(nb,'gh',return_value={'content':{'sha':'fixture'}}) as push:
        nb.cycle(p,send)
        nb.cycle(p,send)
        assert push.call_count==4
    print('windows','login, sync, mirror, conflict, isolation, private backup and retry OK')
