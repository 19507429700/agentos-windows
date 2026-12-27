"""Account-owned declarative classification, compatible with the cloud rules store."""
import json

AI_SOURCES={'codex','workbuddy','claude','grokbot','zcode','antigravity','chatgpt','deepseek'}
PRIVATE_CHAT_SOURCES={'wechat','feishu'}
PREFIX='classification-v1:'

def rules_from_rows(rows):
    latest={}
    for row in sorted(rows,key=lambda r:(r.get('created',0),r.get('id',''))):
        if not row.get('scope','').startswith(PREFIX): continue
        try:
            rule=json.loads(row['scope'][len(PREFIX):]);key=rule['key']
            if not isinstance(key,str) or not key or rule.get('source') not in AI_SOURCES|{'*'} or rule.get('action') not in ('claim','exclude','publish'): continue
            if not isinstance(rule.get('keyword',''),str) or len(rule.get('keyword',''))>80: continue
            latest[key]={**rule,'target':row.get('target','private'),'created':row.get('created',0)}
        except (ValueError,KeyError,TypeError): continue
    return sorted((r for r in latest.values() if r.get('enabled',True)),key=lambda r:r['created'])

def matches(rule,row):
    return row.get('kind')=='chat' and row.get('source') in AI_SOURCES and row.get('claim')=='pending' and (rule['source']=='*' or rule['source']==row['source']) and rule.get('keyword','').casefold() in ((row.get('display_title') if rule.get('display') and rule['action']!='publish' else None) or row.get('title','')).casefold()

def apply_rules(profile,send):
    """Only pending records are eligible; manual/private/excluded choices win."""
    rules=rules_from_rows(send(profile,'/api/rules'))
    if not rules: return {'matched':0,'applied':0}
    rows=send(profile,'/api/resources');groups={};matched=0;applied=0
    for row in rows:
        for rule in rules:
            if matches(rule,row):
                groups.setdefault((rule['action'],rule['target']),[]).append(row['id']);matched+=1;break
    for (action,target),ids in groups.items():
        if action=='publish': send(profile,'/api/projects/'+target)
        for start in range(0,len(ids),500):
            batch=ids[start:start+500]
            send(profile,'/api/classify',{'ids':batch,'action':'exclude' if action=='exclude' else 'claim'})
            if action=='publish': send(profile,'/api/classify',{'ids':batch,'action':'publish','project_id':target})
            applied+=len(batch)
    return {'matched':matched,'applied':applied}

def normalize_private_chats(profile,send):
    rows=send(profile,'/api/resources')
    ids=[r['id'] for r in rows if r.get('kind')=='chat' and r.get('source') in PRIVATE_CHAT_SOURCES and r.get('claim')=='pending']
    for start in range(0,len(ids),500): send(profile,'/api/classify',{'ids':ids[start:start+500],'action':'private'})
    return len(ids)
