"""AgentOS chat references and chunk sizes for member clients."""
from pathlib import PurePosixPath
import re


def safe_reference(value):
    value=value.strip().replace('\\','/')
    prefix='spaces/me/raw/'
    if value.startswith(prefix):value=value[len(prefix):]
    elif value.startswith('raw/'):value=value[4:]
    else:return None
    parts=value.split('/')
    if len(parts)!=4 or parts[0] not in ('wechat','feishu') or parts[1] not in ('images','files'):return None
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',parts[2]):return None
    if any(p in ('','.','..') or ':' in p or any(ord(c)<32 for c in p) for p in parts):return None
    if PurePosixPath(value).suffix.lower() in ('.env','.key','.pem','.db','.sqlite','.sqlite3','.pfx','.p12'):return None
    return 'raw/'+value


def references(content):
    """Parse only exact collector message/continuation formats, not prose paths."""
    day='';message=None;entries=[];ai=False
    for lineno,line in enumerate(content.splitlines(),1):
        if line.startswith('--- ') and line.endswith(' ---'):
            section=re.fullmatch(r'--- ai/(\d{4}-\d\d-\d\d)/(?:workbuddy|codex|claude|grokbot)-[a-f0-9]{16}\.md ---',line)
            ai=bool(section)
            if ai:day=section[1];message=None;continue
        if ai:
            match=re.fullmatch(r'- (\d\d:\d\d:\d\d) 用户：(.+)',line)
            if not match:continue
            for marker in re.finditer(r'\[(截图|文件 [^\]\n]{1,180})\] 可看：spaces/me/(raw/ai/(images|files)/([0-9-]{10})/([a-f0-9]{12}(?:-[^\s/\\:]{1,60})?\.[a-zA-Z0-9]{2,5}))(?=$|[\s，。；、,;:：)）])',match[2]):
                tag,ref,folder,dt,name=marker.groups()
                img=folder=='images'
                allowed=('png','jpg','jpeg','bmp','gif','webp') if img else ('pdf','doc','docx','ppt','pptx','xls','xlsx','txt','md','csv')
                if dt!=day or img!=(tag=='截图') or name.split('.')[-1] not in allowed:continue
                entries.append(dict(day=day,time=match[1],sender='用户',line=lineno,message=line[:300],kind='image' if img else 'file',reference=ref,name=name))
            continue
        date=re.fullmatch(r'--- (?:wechat|feishu)/(\d{4}-\d{2}-\d{2})/[^\n]+ ---',line)
        if date:day=date[1];message=None;continue
        m=re.match(r'^- (\d{2}:\d{2}(?::\d{2})?) ([^：\n]{1,100})：(.*)$',line)
        if m:
            message={'day':day,'time':m[1],'sender':m[2],'line':lineno,'message':line[:300]}
            text=m[3]
            image=re.fullmatch(r'\[图片\] 可看：(.+)',text)
            file=re.fullmatch(r'\[文件\] (.+)',text)
            if image:entries.append({**message,'kind':'image','reference':safe_reference(image[1]),'name':PurePosixPath(image[1].replace('\\','/')).name})
            elif file:entries.append({**message,'kind':'file','reference':None,'name':file[1][:180]})
            elif text.strip()=='[图片]':entries.append({**message,'kind':'image','reference':None,'name':'未归档图片'})
        elif message and re.fullmatch(r'  （已存，可读正文：.+）',line):
            ref=safe_reference(line[len('  （已存，可读正文：'):-1])
            if entries and entries[-1]['line']==message['line'] and entries[-1]['kind']=='file':entries[-1]['reference']=ref
        elif line and not line.startswith('  '):message=None
    return entries


CHUNK=1024*1024
MAX_FILE=100*1024*1024
