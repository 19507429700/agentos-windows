"""Single-file AI reading copies and explicit Codex thread provenance."""
import hashlib,json,os,re,sqlite3,tempfile
from contextlib import closing
from pathlib import Path
from .chat_context import markdown

KEY=re.compile(r'conversation:(codex|workbuddy|claude|grokbot|zcode|antigravity):([a-f0-9]{16})')

def internal_threads(home):
    """Only typed subagent metadata is evidence. Empty titles and repeated text are not."""
    result={}
    try:
        dbpath=Path(home)/'state_5.sqlite'
        if not dbpath.is_file():return result
        with closing(sqlite3.connect(dbpath.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
            for sid,source in db.execute("SELECT id,source FROM threads WHERE source LIKE '%subagent%'"):
                try:meta=json.loads(source)
                except (ValueError,TypeError):continue
                agent=meta.get('subagent') if isinstance(meta,dict) else None
                if not isinstance(agent,dict):continue
                spawn=agent.get('thread_spawn')
                if agent.get('other')=='guardian':kind='guardian'
                elif isinstance(spawn,dict) and spawn.get('parent_thread_id') and spawn['parent_thread_id']!=sid:kind='subagent'
                else:continue
                result['conversation:codex:'+hashlib.sha256(sid.encode()).hexdigest()[:16]]=kind
    except (OSError,sqlite3.Error):
        return {}
    return result

def separate(items,status):
    meta=internal_threads(os.path.expandvars(os.environ.get('CODEX_HOME',str(Path.home()/'.codex'))))
    proof={}
    public=[]
    for item in items:
        ext=item['external_id']
        if item['kind']=='chat' and item['source']=='codex' and ext in meta:
            if status.get('thread_metadata') and hashlib.sha256(('codex\0'+ext).encode()).hexdigest() not in status.get('blocked',[]):
                proof[ext]=[meta[ext],hashlib.sha256(item['content'].encode()).hexdigest()]
            continue
        public.append(item)
    return public,proof

def atomic(path,data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as tmp:
        name=Path(tmp.name)
        tmp.write(data)
    try:os.replace(name,path)
    finally:name.unlink(missing_ok=True)

def mirror(items,state,hidden=()):
    state=Path(state)
    if state.is_symlink():raise ValueError('归档目录不可使用符号链接')
    state.mkdir(mode=0o700,exist_ok=True)
    root=Path(state)/'ai-dialogues'
    manifest=Path(state)/'ai-dialogues.json'
    if root.is_symlink() or manifest.is_symlink():raise ValueError('归档目录不可使用符号链接')
    old=json.loads(manifest.read_text('utf8')) if manifest.exists() else {}
    updated=conflicts=total=0
    index=dict(old)
    for key in hidden:
        match=KEY.fullmatch(key)
        if not match:continue
        path=root/(match[1]+'-'+match[2]+'.md')
        if path.name not in old or path.is_symlink() or not path.is_file():continue
        if hashlib.sha256(path.read_bytes()).hexdigest()!=old[path.name]:
            conflicts+=1
            continue
        recovery=state/'ai-recovery'
        if recovery.is_symlink():raise ValueError('恢复目录不可使用符号链接')
        recovery.mkdir(mode=0o700,exist_ok=True)
        os.replace(path,recovery/(old[path.name]+'-'+path.name))
        del index[path.name]
    for item in items:
        m=KEY.fullmatch(item['external_id'])
        if not m or item['kind']!='chat' or item['source']!=m[1]:continue
        root.mkdir(mode=0o700,exist_ok=True)
        target=root/(m[1]+'-'+m[2]+'.md')
        total+=1
        if target.is_symlink():
            conflicts+=1
            continue
        blob=markdown(item['content'])
        digest=hashlib.sha256(blob).hexdigest()
        if target.exists():
            previous=hashlib.sha256(target.read_bytes()).hexdigest()
            if previous==digest:
                index[target.name]=digest
                continue
            if old.get(target.name)!=previous:
                conflicts+=1
                continue
        atomic(target,blob)
        index[target.name]=digest
        updated+=1
    if index!=old:atomic(manifest,json.dumps(index,sort_keys=True).encode())
    return dict(total=total,updated=updated,conflicts=conflicts)
