"""Run once from the enrolled computer. Only personal knowledge Markdown is transferred."""
import json,hashlib,sys,subprocess,os,re,stat
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler,HTTPRedirectHandler

STATE=Path.home()/'.agentos'
URL='https://team.bitflows.cn'
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):return None

def read(root):
    # A new installation can have an archive before the first local daily review.
    try:
        info=root.lstat()
    except FileNotFoundError:
        if root.name=='kb' and (root.parent/'raw').is_dir():
            return {}
        raise
    if not stat.S_ISDIR(info.st_mode) or getattr(info,'st_file_attributes',0)&1024:
        raise ValueError('知识库必须是本机目录，不能为链接')
    files={}
    for name in ['profile.md','decisions.md','people','projects','daily']:
        node=root/name
        if not node.exists():continue
        def safe(f):
            if f.is_symlink() or getattr(f.lstat(),'st_file_attributes',0)&1024 or not f.resolve().is_relative_to(root.resolve()):
                raise ValueError('知识库路径含链接，请先核对')
        safe(node)
        for f in node.glob('*.md') if node.is_dir() else [node]:
            safe(f)
            key=f.relative_to(root).as_posix()
            if not re.fullmatch(r'(?:profile|decisions|daily/\d{4}-\d\d-\d\d|(?:people|projects)/[^/\\:\x00-\x1f]{1,140})\.md',key):raise ValueError('存在不符合命名规则的笔记')
            files[key]=f.read_text('utf-8-sig')
    if root.is_symlink() or getattr(root.lstat(),'st_file_attributes',0)&1024:raise ValueError('知识库不能为链接')

    return files

def digest(t):return hashlib.sha256(t.encode()).hexdigest()
def manifest(files):return digest(json.dumps(sorted((k,digest(v)) for k,v in files.items()),ensure_ascii=False))

def request(p,path,data=None):
    headers={'Content-Type':'application/json'}
    if path!='/api/storage/health':headers['Authorization']='Bearer '+p['token']
    req=Request(URL+path,data=json.dumps(data,ensure_ascii=False).encode() if data else None,headers=headers)
    with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=90) as r:return json.load(r)

def stop_local():
    if sys.platform=='win32':
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',"""
$ErrorActionPreference='Stop'
$t=Get-ScheduledTask | Where-Object { $_.TaskName -eq 'AgentOS-daily-review' }
if (!$t) {exit 0}
if ($t.State -in 'Running','Queued') {throw 'Local review in progress'}
if ($t.State -ne 'Disabled'){Disable-ScheduledTask -InputObject $t | Out-Null}
if ((Get-ScheduledTask -TaskName 'AgentOS-daily-review' -TaskPath '\\').State -ne 'Disabled') {throw 'Local task not disabled'}
"""],check=True)
    elif sys.platform=='darwin':
        domain='gui/'+str(os.getuid())
        service=domain+'/com.agentos.daily-review'
        def state():return subprocess.run(['launchctl','print',service],capture_output=True,text=True)
        if 'state = running' in state().stdout:raise ValueError('本机正在复盘，完成后重试')
        subprocess.run(['launchctl','disable',service],check=True)
        if state().returncode==0:subprocess.run(['launchctl','bootout',service],check=True)
        if state().returncode==0:raise ValueError('本机任务未停用')
    else:raise ValueError('未知系统')

def migrate(p,root,ask=True,expected=None):
    url='/api/personal-review'
    health=request(p,'/api/storage/health')
    if health.get('mode')!='cloud' or not p.get('expected_instance') or health['instance']!=p['expected_instance']:raise ValueError('服务器不匹配')
    account=request(p,'/api/me')['user']
    if account['id']!=p['user_id']:raise ValueError('账号不匹配')
    if not request(p,'/api/sync/status')['enabled']:raise ValueError('资料同步已暂停')
    old=request(p,url)
    files=read(root)
    key=manifest(files)
    if expected is not None and (expected!=key or old.get('imported')):
        raise ValueError('清单或云端接管状态已变化，请重新核对。')
    print(account.get('name') or account['id'],len(files),'份个人笔记。仅上传到本人小窝，云端每日复盘会将已同步资料节选交给个人模型，可能计费。')
    if ask and input('确认其他电脑未重复复盘，并同意移交？输入 YES 继续：').strip()!='YES':return
    if old.get('imported') and not old['enabled']:raise ValueError('本人已暂停复盘，未自动恢复')
    # Stage the complete manifest before touching the local schedule.
    data=dict(op='stage',device=p['device'],files=files,manifest=key,consent=True)
    resp=request(p,url,data)
    if resp.get('manifest')!=key or resp.get('verified')!=len(files):raise ValueError('上传未核实，本机继续运行')
    if manifest(read(root))!=key:raise ValueError('笔记有改动，请重新执行')
    stop_local()
    print('已停用本机每日复盘，采集、备份和飞书消息接收设置保持不变。')
    try:
        if manifest(read(root))!=key:raise ValueError('笔记有改动')
        resp=request(p,url,dict(op='activate',device=p['device'],manifest=key,stopped=True,consent=True))
        final=request(p,url)
        if final['enabled'] and final['count']>=len(files) and resp.get('manifest')==key:
            checkpoint(p,files)
            print('CLOUD REVIEW READY',len(files))
            return True
    except Exception:
        pass
    raise ValueError('接管结果未确认。为避免重复计费，本机复盘保持停用。可重新执行移交，或查看网站个人记忆。')


def marker(p):
    return STATE/('review-'+digest(json.dumps([p['user_id'],p['device'],p['expected_instance']]))+'.json')

def checkpoint(p,files):
    STATE.mkdir(parents=True,exist_ok=True)
    path=marker(p)
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps({k:digest(v) for k,v in files.items()}),'utf8')
    tmp.replace(path)
