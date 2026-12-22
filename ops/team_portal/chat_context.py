"""Interpret archive lines for presentation only. Never rewrite stored messages."""
import re

TURN = re.compile(r'^- (?:(\d\d:\d\d(?::\d\d)?) )?(用户|User|AI 回复[^：:\n]*|Assistant)[：:]\s*(.*)$', re.I)
HTTP = re.compile(r'^(?:unexpected status(?: code)?|HTTP/[\d.]+|HTTP(?: error)?|error)?\s*[: ]?\s*([45]\d\d)\b', re.I)
LOG = re.compile(r'^(?:Traceback \(most recent|File ".+", line |at \S+\s*\(|PS [A-Z]:\\|[A-Z]:\\|(?:\w*Error|Exception):|(?:\d{4}-\d\d-\d\d[ T])?\d\d:\d\d:\d\d.*(?:ERROR|WARN|INFO)|[.#]?\w+\s*\{[^}]*:|<!doctype|</?\w+[\s>]|[{}]|[\w.-]+\.(?:docx?|pdf|xlsx?|pptx?|png|jpg|txt|md|csv|log)$)',re.I)
RESUME = re.compile(r'^(?:请)?(?:继续|接着|刚才关机了|刚刚关机了|重启了)(?:刚才|刚刚|电脑|关机了?|重启了?|断电了?|那个|上次|之前|的|任务|执行|吧|一下|[，,。！!？? ])*$')
ASK = re.compile(r'(?:这个|这是|这)?(?:啥意思|什么意思|怎么回事|怎么解决|怎么处理|为什么报错|怎么办)[？?！!。]*$')

def requests(text, literal=False):
    mode = ''
    fenced = False
    stamp = None
    for raw in text.splitlines():
        m = TURN.match(raw)
        if not m:
            if raw.startswith('## My request:'):
                mode = ''
                yield raw
            continue
        when, role, line = m.groups()
        if role.lower() not in ('用户','user'):
            mode, fenced, stamp = '', False, None
            continue
        if when != stamp:
            if mode in ('log','html','approval','file','quote'):mode = ''
            stamp = when
        line = re.sub(r'</?user_query>', '', line, flags=re.I).strip()
        if line.startswith('The following is the Codex agent history'):mode='approval'
        if mode=='approval':continue
        if '<long_text_quote>' in line or mode=='quote':
            mode='quote'
            if '</long_text_quote>' not in line:continue
            mode=''
            line=line.split('</long_text_quote>',1)[1].strip()
        line=re.sub(r'^(?:@(?:(?:skill|image#\d+):)?(?:"[^"]+"|[^\s"]+)\s+)+', '', line).strip()
        line=re.sub(r'^(?:\[(?:文件 [^\]]+|截图|图片)\](?:（[^）]+）| 可看：\S+)?\s*)+', '', line)
        line=re.sub(r'^https?://[^\s\u4e00-\u9fff]+\s*(?=[\u4e00-\u9fff])','',line)
        if line.startswith(('www.','@skill:', 'Host: Retained','Retained source order:')):continue
        if line.startswith('# AGENTS.md instructions'):
            mode='instructions'
            continue
        if mode=='instructions':
            if '</INSTRUCTIONS>' in line:mode=''
            continue
        if line.startswith('## My request:'):
            mode, fenced = '', False
            line = line.partition(':')[2].strip()
        elif line.startswith(('# Files mentioned', '# Files pasted', '<attached_file', '<file_content', '<document>')):
            mode = 'file'
            continue
        elif line.startswith(('</attached_file','</file_content','</document>')):
            mode = ''
            continue
        elif mode == 'file':
            continue
        if line.startswith(('~~~',chr(96)*3)):
            fenced = not fenced
            continue
        if fenced:continue
        status = HTTP.match(line)
        if status and (re.search(r'(?i)forbidden|not found|error|unauthorized|<html|bad gateway',line) or line.lower().startswith(('http','unexpected'))):
            mode = 'html' if '<html' in line.lower() else 'log'
            if not literal:yield 'HTTP '+status[1]+' 错误排查'
            elif ASK.search(line):yield ASK.search(line)[0]
            continue
        if line.lower().startswith(('<html','<!doctype','<head','<style','<script')):mode='html'
        if mode == 'html' and '</html>' in line.lower():
            line = re.split('</html>',line,flags=re.I)[-1].strip()
            mode = 'log'
        if mode == 'html':continue
        if LOG.match(line) or mode == 'log':
            mode = 'log'
            question = ASK.search(line)
            if question:yield question[0]
            continue
        if not literal and RESUME.fullmatch(line):continue
        yield line

def first_words(text):
    """Quote only an archived user line. Do not generate an opening from model output."""
    for item in requests(text, literal=True):
        line=item.strip()
        if not line or line.startswith(('#','<','[截图','[文件','[图片','Image attachment:',
                'Distinguish instructions','Pasted text contains','---','>>>','The following is',
                '默认使用中文','用户明确要求','记录日期','- 默认使用中文')):continue
        if re.match(r'(?i)^(?:[a-z]:[\\/]|/Users/|/home/|https?://|[a-z_-]+-clipboard-)',line):continue
        if re.search(r'(?i)password\s*[:=]|api[_ -]?key\s*[:=]|token=|密码[:：=]|sk-[\w-]+',line):continue
        return line[:240]+('…' if len(line)>240 else '')
    return ''

def lead(text):
    words=first_words(text)
    if not words:return '未找到可核实的用户原话，以下保留现有归档。'
    return ('首条可核实的用户原话（开头可能缺失）' if opening(text) else '首条可核实的用户原话')+'：'+words

def markdown(text):
    # Keep the transcript intact, including material, prior replies and source dates.
    return (lead(text)+'\n\n---\n\n'+text).encode('utf-8')

def opening(text):
    lines = []
    for raw in text.splitlines():
        m = TURN.match(raw)
        if not m:continue
        if m[2].lower() in ('用户','user'):
            if not lines:return []
            break
        lines.append(m[3])
        if len(lines)==4:break
    return lines

def earlier(db, uid, row):
    """Find an exact shared opening with preceding user context, within one owner."""
    if row.get('owner') != uid or row.get('source')!='codex' or row.get('kind')!='chat':return None
    prefix = opening(row['content'])
    if not prefix:return None
    result = {'partial':True}
    if len(prefix)<3 or sum(map(len,prefix))<180:return result
    for rid,body in db.execute("""SELECT id,content FROM resources WHERE owner=? AND id<>?
            AND source='codex' AND kind='chat' AND claim<>'excluded' AND instr(content,?)>0
            ORDER BY length(content) DESC LIMIT 8""",(uid,row['id'],max(prefix,key=len))):
        history = []
        before = []
        for raw in body.splitlines():
            m = TURN.match(raw)
            if not m:continue
            if m[2].lower() in ('用户','user'):
                if history:before=[]
                history=[]
                before.append(raw)
            elif before:
                history.append(m[3])
                if history[-len(prefix):]==prefix:
                    return dict(result,related=rid,previous='\n'.join(before)[-1200:])
    return result
