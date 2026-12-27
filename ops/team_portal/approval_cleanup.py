"""Quarantine only cloud-confirmed automatic reviews matching the local archive and DB."""
from contextlib import contextmanager, closing
from pathlib import Path
import hashlib,json,os,re,sqlite3,time,zipfile

def signature(key):
    return hashlib.sha256(('codex\0conversation:codex:'+key).encode()).hexdigest()

@contextmanager
def collector_lock(state):
    with (state/'collect-ai.lock').open('a+b') as h:
        if not h.tell():h.write(b'0');h.flush()
        h.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(h.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(h.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield

def cleanup(raw,state,cache,blocked,detect,dest,expected=None,preview=False,confirmed=None):
    raw,state,cache,dest=map(lambda f:Path(f).resolve(),(raw,state,cache,dest))
    dbpath=state/'ai_chats.db'
    if not blocked or raw.name!='raw' or not dbpath.is_file() or dbpath.is_symlink():return [] if preview else 0
    if dest.is_relative_to(raw) or dest.is_relative_to(raw.parent):raise ValueError('恢复副本不能存放在同步范围内')
    def checked(f,parent):
        return f.is_file() and f.resolve()==f and f.is_relative_to(parent) and f.stat().st_nlink==1
    with collector_lock(state),closing(sqlite3.connect(dbpath.as_uri()+'?mode=rw',uri=True)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        chosen=[]
        for sid, in db.execute("SELECT DISTINCT session FROM messages WHERE src='codex'"):
            key=hashlib.sha256(sid.encode()).hexdigest()[:16]
            if signature(key) not in blocked:continue
            if db.execute("SELECT 1 FROM dirty WHERE src='codex' AND session=?",(sid,)).fetchone():continue
            arc=cache/(hashlib.sha256(('conversation:codex:'+key).encode()).hexdigest()+'.zip')
            if not checked(arc,cache):continue
            if isinstance(blocked,dict) and hashlib.sha256(arc.read_bytes()).hexdigest()!=blocked[signature(key)]:continue
            rows=db.execute("SELECT id,at,day,role,text FROM messages WHERE src='codex' AND session=? ORDER BY day,at,id",(sid,)).fetchall()
            days={}
            for _,at,day,role,text in rows:
                if not re.fullmatch(r'\d{4}-\d\d-\d\d',day):raise ValueError('归档日期异常')
                label='用户' if role=='user' else 'AI 回复（待核实）'
                days.setdefault(day,[]).extend('- '+at[11:19]+' '+label+'：'+line for line in text.splitlines() if line.strip())
            files={raw/'ai'/day/('codex-'+key+'.md'):lines for day,lines in days.items()}
            if any(not checked(f,raw) for f in files):continue
            if not detect('\n'.join(l for lines in days.values() for l in lines)):continue
            with zipfile.ZipFile(arc) as z:
                if sorted(z.namelist())!=sorted(f.relative_to(raw).as_posix() for f in files):continue
                if not all(f.read_text('utf-8-sig').splitlines()[7:]==lines and z.read(f.relative_to(raw).as_posix())==f.read_bytes() for f,lines in files.items()):continue
            chosen.append((sid,key,rows,files,arc))
        if expected is not None and len(chosen)!=expected:raise ValueError('候选数量已变化，未处理')
        keys=sorted(signature(row[1]) for row in chosen)
        if preview:return keys
        if confirmed is not None and set(keys)!=confirmed:raise ValueError('审批清单变化')
        if not chosen:return 0
        dest.mkdir(parents=True,exist_ok=True,mode=0o700)
        backup=dest/('reviews-'+str(time.time_ns())+'.zip')
        sources={}
        with zipfile.ZipFile(backup,'x',compression=zipfile.ZIP_DEFLATED) as z:
            for sid,key,rows,files,arc in chosen:
                z.writestr('rows/'+key+'.json',json.dumps([sid,rows],ensure_ascii=False))
                for f in files:sources[f]='raw/'+f.relative_to(raw).as_posix()
                sources[arc]='cache/'+arc.name
            for f,name in sources.items():z.write(f,name)
        with zipfile.ZipFile(backup) as z:
            if z.testzip() is not None:raise ValueError('恢复副本校验失败')
            for f,name in sources.items():
                if f.read_bytes()!=z.read(name):raise ValueError('归档已变化')
            try:
                for sid,key,rows,files,arc in chosen:
                    if db.execute("DELETE FROM messages WHERE src='codex' AND session=?",(sid,)).rowcount!=len(rows):raise RuntimeError('消息数不符')
                for f,name in sources.items():
                    if not checked(f,cache if name.startswith('cache/') else raw) or f.read_bytes()!=z.read(name):raise ValueError('文件变化')
                    f.unlink()
                db.commit()
            except BaseException:
                db.rollback()
                for f,name in sources.items():
                    if not f.exists():
                        with f.open('xb') as h:h.write(z.read(name))
                raise
        return len(chosen)

def reconcile(profile,approvals,detect):
    """Only operate on the enrolled machine's matching archive, never another user's paths."""
    raw=Path(profile['roots']['raw']).resolve()
    cache=Path(profile['state_dir']).resolve()/'conversation-cache'
    state=Path(os.environ.get('AGENTOS_STATE_DIR',str(Path.home()/'.agentos'))).expanduser()
    def local_keys():
        return {signature(f.stem[6:]) for f in (raw/'ai').glob('*/codex-*.md')
                if re.fullmatch('codex-[a-f0-9]{16}',f.stem)}
    matches=local_keys() & set(approvals)
    if not matches:return {'removed':0,'remaining':0}
    removed=cleanup(raw,state,cache,{k:approvals[k] for k in matches},detect,state/'approval-recovery')
    return {'removed':removed,'remaining':len(matches)-removed}
