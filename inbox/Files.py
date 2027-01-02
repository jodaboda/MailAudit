import rules,deposits
import argparse, contextlib, datetime, fcntl, hashlib, json, os, re, sqlite3, sys, time
from collections import Counter, defaultdict
from pathlib import Path
from email.utils import getaddresses


ROOT=Path.home()/'.local/share/mailaudit'
HEX=re.compile('[a-fA-F0-9]{1,40}')
def require(ok,msg):
    if not ok:raise RuntimeError(msg)
def query(file,sql,optional=False):
    if optional and not file.exists():return []
    with contextlib.closing(sqlite3.connect(file.resolve().as_uri()+'?mode=ro',uri=True)) as c:
        return c.execute(sql).fetchall()
def norm(s):return ' '.join(s.casefold().split())
def tax_sender(address):
    address=norm(address).rstrip('.')
    if address=='irs@service.govdelivery.com':return True
    local,sep,domain=address.rpartition('@')
    return bool(local and sep and any(domain==root or domain.endswith('.'+root)
               for root in ('irs.gov','ftb.ca.gov','treasury.gov')))

def tax_subject(subject):
    return bool(re.search(r'\b(?:irs|tax[ -]+board)\b',norm(subject)))

def receipt(subject):return 'receipt' in norm(subject)
# Subject heuristics only. Preserve earlier literal order-confirmation protection.
PURCHASE = re.compile(
    r"\b(?:invoice[s]?|e ?invoices?|bill of sale|sales slip|proof of purchase|"
    r"itemi[sz]ed (?:bill|statement|summary|charges|order)|"
    r"(?:order|purchase|payment|transaction) (?:details|summary|breakdown|confirmation|confirmed|acknowledg[e]?ment)|"
    r"confirmation of (?:your |the )?(?:purchase|order|payment)|"
    r"(?:thank you|thanks) for (?:your (?:[\w]+ ){0,4}(?:order|purchase|payment)|ordering|purchasing|shopping with us)|"
    r"(?:we ve|we have|we) (?:received|confirmed) your order|"
    r"(?:order|purchase) (?:has been |is |was )?(?:received|confirmed|placed)|"
    r"order (?:number |no |id )?[\w]+(?: [\w]+){0,3} (?:is |has been )?confirmed)\b"
)
def order_record(subject):
    s=norm(subject)
    return 'order confirmation' in s or bool(PURCHASE.search(re.sub(r'[\W_]+',' ',s)))

def family(s):return (norm(s)+'/').startswith('friends & family/')
def fingerprint(values):return hashlib.sha256(json.dumps(values,sort_keys=True).encode()).hexdigest()
class Pacer:
    def __init__(self):
        self.next=0
    def wait(self,path,post):
        cost=20 if post else 40 if path.startswith('threads/') else 20
        delay=self.next-time.monotonic()
        if delay>0:time.sleep(delay)
        self.next=time.monotonic()+cost/90

class Retry(Exception):
    def __init__(self,status,after=0):
        self.status=status
        self.after=after

def login(account,write=False):
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.auth.transport.requests import AuthorizedSession
    config=json.loads((ROOT/'credentials.json').read_text())['installed']
    require(config['auth_uri']=='https://accounts.google.com/o/oauth2/auth' and config['token_uri']=='https://oauth2.googleapis.com/token','Unexpected OAuth configuration.')
    flow=InstalledAppFlow.from_client_config({'installed':config},['https://www.googleapis.com/auth/gmail.'+('modify' if write else 'readonly')],autogenerate_code_verifier=True)
    cred=flow.run_local_server(host='127.0.0.1',port=0,access_type='offline',prompt='consent select_account',login_hint=account,timeout_seconds=1800,authorization_prompt_message='Sign in to the matching Gmail account in the browser.')
    require(cred.refresh_token,'Google did not grant offline access. Restart and approve offline access for the long run.')
    session=AuthorizedSession(cred)
    pacer=Pacer()
    from requests.exceptions import Timeout,ConnectionError
    def request(path,params=None,post=False,body=None):
        if post:require(write and re.fullmatch(r'messages/[a-fA-F0-9]{1,40}/(?:trash|untrash|modify)',path),'Unsupported operation.')
        pacer.wait(path,post)
        url='https://gmail.googleapis.com/gmail/v1/users/me/'+path
        try:res=session.request('POST' if post else 'GET',url,params=params,json=body,timeout=60,allow_redirects=False)
        except (Timeout,ConnectionError):raise Retry('network')
        if res.status_code==404 and not post:return {}
        if res.status_code in (429,500,502,503,504) or (res.status_code==403 and 'ratelimit' in res.text.lower()):
            after=res.headers.get('Retry-After','')
            seconds=int(after) if after.isdigit() else 0
            if after and not after.isdigit():
                from email.utils import parsedate_to_datetime
                try:seconds=max(0,int(parsedate_to_datetime(after).timestamp()-time.time())+1)
                except (ValueError,TypeError,OverflowError):pass
            raise Retry(res.status_code,seconds)
        require(res.status_code==200,'Google HTTP '+str(res.status_code)+' · stopped. Check authorization and quota.')
        return res.json()
    require(norm(request('profile')['emailAddress'])==norm(account),'Wrong Google account. Stopped.')
    return request


def guard(addr,sub):
    if tax_sender(addr) or tax_subject(sub):return 'Tax or Treasury'
    if receipt(sub) or order_record(sub):return 'Receipt, invoice or purchase record'
    if 'incident' in norm(sub):return 'Incident'
    if deposits.mobile(sub) and deposits.failed(sub):return 'Failed transaction'
    if re.search(r'\b(deposit|payment|transfer)\b',norm(sub)) and re.search(r"failed|couldn.t|weren.t able|unable|rejected|declined|reversed|not accepted|unsuccessful",norm(sub)):return 'Failed transaction'
    return ''

import secrets,webbrowser,threading,shutil
from http.server import HTTPServer,BaseHTTPRequestHandler
def eta(seconds):
    if seconds is None:return 'estimating'
    s=int(seconds);h,s=divmod(s,3600);m,s=divmod(s,60)
    return f'{h}h {m:02}m' if h else f'{m}m {s:02}s' if m else f'{s}s'

class Panel:
    def __init__(self,n):
        self.n=n;self.done=0;self.note='';self.stop=threading.Event()
        self.tty=sys.stdout.isatty() and os.getenv('TERM')!='dumb'
    def paint(self):
        frame=0
        while not self.stop.is_set():
            word='working';j=frame%7;word=word[:j]+word[j].upper()+word[j+1:]
            left=self.n-self.done
            remain=(time.monotonic()-self.start)*left/self.done if self.done else None
            lines=[' MailAudit · '+word+'...',f' Thread {min(self.done+1,self.n):,} / {self.n:,}   Remaining {left:,}',f' ETA  {eta(remain)}', ' '+self.note]
            w=min(48,max(16,shutil.get_terminal_size().columns-4))
            def fmt(i,line):
                text=line[:w].ljust(w)
                return ('\033[1;96m'+text+'\033[0m') if i==2 else text
            out=['┌'+'─'*w+'┐']+['│'+fmt(i,line)+'│' for i,line in enumerate(lines)]+['└'+'─'*w+'┘']
            print(('\033[5A\r' if frame else '')+'\n'.join(out),end='',flush=True)
            frame+=1;self.stop.wait(2/7)
    def __enter__(self):
        self.start=time.monotonic()
        if self.tty:
            self.thread=threading.Thread(target=self.paint,daemon=True);self.thread.start()
        return self
    def __exit__(self,*args):
        self.stop.set()
        if self.tty:self.thread.join();print()

def catalog(api,prefs):
    labels={x['id']:x['name'] for x in api('labels')['labels'] if x['type']=='user'}
    saved=set(prefs.get('fixed',[])) | set(prefs.get('selected',[]))
    require(saved <= labels.keys(),'Protected label missing. Refresh the scanner configuration.')
    roots=tuple(norm(labels[k])+'/' for k in saved)
    protected={k for k,name in labels.items() if family(name) or (norm(name)+'/').startswith(roots)}
    return labels,protected

def getthread(api,t):
    require(HEX.fullmatch(t),'Invalid thread ID')
    x=api('threads/'+t,dict(format='metadata',metadataHeaders=['From','Subject'],fields='id,messages(id,threadId,labelIds,internalDate,payload(headers))'))
    if not x:return []
    require(x.get('id')==t and x.get('messages'),'Incomplete thread response')
    result=[]
    for v in x['messages']:
        require(v['threadId']==t and HEX.fullmatch(v['id']),'Mismatched message ID')
        h=defaultdict(list)
        for a in v.get('payload',{}).get('headers',[]):h[a['name'].lower()].append(a['value'])
        a=getaddresses(h['from'])
        addr=norm(a[0][1]) if len(a)==1 and len(h['subject'])<=1 else ''
        date=datetime.datetime.fromtimestamp(int(v.get('internalDate',0))/1000,datetime.timezone.utc).date().isoformat()
        result.append(dict(id=v['id'],date=date,addr=addr,sub=(h['subject'] or [''])[0],labels=sorted(v.get('labelIds',[])),unknown=not v.get('internalDate') or 'labelIds' not in v))
    require(len({m['id'] for m in result})==len(result),'Duplicate message ID')
    return sorted(result,key=lambda m:(m['date'],m['id']))

def active(group):
    return [m for m in group if 'TRASH' not in m['labels']]

import discovery
PUBLIC=json.loads(Path(__file__).with_name('cleanup-rules.json').read_text())
SEVEN=PUBLIC['subject_contains']
require(PUBLIC['minimum_age_days']==7 and all(isinstance(s,str) and s.strip() for s in SEVEN),'Invalid generic rules')
def hit(m):
    a,s=m['addr'],m['sub']
    text=rules.clean(s)
    for term in SEVEN:
        if term in text:return (term,7)
    return rules.match(a,s)

def policy(group,labels,blocked=(),protected=()):
    hard=set()
    for m in group:
        if set(m['labels']).intersection(blocked):hard.add('Protected label')
        if m['addr'].casefold() in protected:hard.add('Protected sender')
        for flag,reason in [('STARRED','Starred'),('IMPORTANT','Important')]:
            if flag in m['labels']:hard.add(reason)
    if not any('INBOX' in m['labels'] for m in active(group)):hard.add('Left Inbox')
    current=sorted({labels[k] for m in active(group) for k in m['labels'] if k in labels})
    return sorted(hard),current

def purchase(s):
    return receipt(s) or order_record(s) or bool(re.search(
        r'\b(?:donation|gift|contribution|charitable giving) (?:acknowledg(?:e)?ment|confirmation|summary|record|statement)|'
        r'\b(?:thanks|thank you) for (?:your )?(?:generous )?(?:gift|contribution|donation|donating)|'
        r'\b(?:acknowledg(?:e)?ment of (?:your )?(?:gift|contribution|donation)|tax deductible donation)',rules.clean(s)))

def describe(t,g,labels,blocked,senders,prior,api,protected=()):
    hard,current=policy(g,labels,blocked,protected)
    live=active(g)
    inbound=[m for m in live if 'SENT' not in m['labels']]
    focus=[m for m in inbound if 'INBOX' in m['labels']] or inbound or live or g
    people={m['addr'] for m in live if m['addr']}
    sent=any('SENT' in m['labels'] for m in live)
    label='INFO'
    subj=' '.join(m['sub'] for m in focus)
    record=any(purchase(m['sub']) for m in live)
    if label not in labels.values():label='INFO'
    hits=[hit(m) for m in focus]
    if not sent and len(people)==1 and senders:
        learned=[discovery.matches(m['sub'],m['addr'],senders) for m in live]
        if all(learned) and not any(hits):
            hits=[('Approved phrase · '+learned[0],7)]
    old=[prior.get(m['id']) for m in focus]
    age=min((rules.age(m['date']) for m in live),default=-1)
    decision='Review';why='Needs a decision'
    warning=''
    if not hard and not current:
        for m in live:
            a,s=m['addr'],m['sub']
            if 'DRAFT' in m['labels'] or m['unknown'] or not a:
                warning='Draft or incomplete metadata';break
            if deposits.mobile(s):
                state=deposits.status(api,m['id'],t,s)
                if state!='ready':warning=state;break
            if rules.tax(s) and (not rules.notice(s) or not rules.no_files(api,m['id'])):
                warning='Tax record';break
            if guard(a,s) in ('Failed transaction','Incident','Tax or Treasury'):
                warning=guard(a,s);break
    if hard:why=', '.join(hard)
    elif current:decision='File';label='';why='Archive · preserve existing labels'
    elif warning:why=warning
    elif record:decision='File';why='Receipt, invoice or acknowledgment'
    elif all(hits) and age>=max(h[1] for h in hits):
        decision='Trash';why=hits[0][0]
    elif sent or len(people)>1:
        decision='File';why='You participated' if sent else 'Multiple senders'
    elif any(hits):why='Recent or mixed rule matches'
    elif len(live)>1 and len(people)==1:
        if age>=7:decision='Trash';why='One sender · newest message at least 7 days old'
        else:why='One sender · under 7 days'
    elif any(r and r[6] for r in old):why='Earlier follow-up flag'
    elif all(r and r[7]=='Trash candidate' for r in old) and age>=7:decision='Trash';why='Previous review'
    elif all(r and r[7] in ('Keep','Archive') for r in old):decision='File';why='Previous review'
    if decision=='File' and label and label not in labels.values():
        decision='Review';why='Choose an existing label'
    return dict(id=t,members=g,hard=hard,soft=current,labels=current,sender=focus[-1]['addr'],subject=focus[-1]['sub'] or '(no subject)',date=live[-1]['date'] if live else '',label=label,suggest=decision,why=why)

def defaults(rows):
    return {r['id']:[r['suggest'],r['label'] if r['suggest']=='File' else ''] for r in rows if r['suggest']!='Review' and not r['hard']}

def get(db,k,default=None):
    r=db.execute('select v from state where k=?',(k,)).fetchone()
    return json.loads(r[0]) if r else default
def put(db,k,v):
    db.execute('insert or replace into state values(?,?)',(k,json.dumps(v)))

def scan(db,base,account,prefs,senders,resume):
    raw=login(account)
    def api(*args):
        for n in range(9):
            try:return raw(*args)
            except Retry as e:time.sleep(max(e.after,min(120,5*2**n)))
        raise RuntimeError('Google busy. Run --resume.')
    labels,blocked=catalog(api,prefs)
    prior={}
    old=base/'inbox-cleanup.html'
    if old.exists():
        p=json.JSONDecoder().raw_decode(old.read_text().split('const [account,stamp,total,eligible,rows]=',1)[1])[0]
        if p[0]==account:prior={r[0]:r for r in p[4]}
    token=None;threads=set()
    while True:
        page=api('messages',dict(labelIds='INBOX',maxResults=500,pageToken=token,fields='nextPageToken,messages(threadId)'))
        threads.update(m['threadId'] for m in page.get('messages',[]))
        token=page.get('nextPageToken')
        if not token:break
    sig=fingerprint([account,labels,sorted(blocked),sorted(senders),sorted(prefs.get("protected",())),PUBLIC])
    with db:
        if resume:require(get(db,'building')==sig,'No compatible interrupted scan. Open with bash Run.sh or start --rescan.')
        if not resume:db.execute('delete from cache')
        put(db,'building',sig);put(db,'approved',None)
    done=dict(db.execute('select t,data from cache'))
    todo=sorted(threads-done.keys())
    print(len(threads),'Inbox conversations ·',len(todo),'to inspect · repeat with --resume if interrupted')
    with Panel(len(todo)) as panel:
        for t in todo:
            group=getthread(api,t)
            row=describe(t,group,labels,blocked,senders,prior,api,prefs.get("protected",())) if any('INBOX' in m['labels'] for m in active(group)) else None
            with db:db.execute('insert into cache values(?,?)',(t,json.dumps(row)))
            panel.done+=1
            if panel.done%100==0 and not panel.tty:print(panel.done,'/',len(todo))
    rows=[json.loads(v) for t,v in db.execute('select t,data from cache') if t in threads and v!='null']
    with db:
        put(db,'snapshot',dict(account=account,stamp=datetime.datetime.now().isoformat(timespec='seconds'),rows=rows,choices={v:k for k,v in labels.items() if k not in blocked}))
        put(db,'building',None);put(db,'edits',defaults(rows));put(db,'rev',secrets.token_hex(10))
        db.execute('delete from cache')
    print(len(rows),'conversations ready. Gmail unchanged.')

def validate(snapshot,edits):
    rows={r['id']:r for r in snapshot['rows']}
    require(type(edits)==dict,'Bad selections')
    for t,item in edits.items():
        require(t in rows and type(item)==list and len(item)==2,'Invalid thread')
        r=rows[t];action,label=item
        require(not r['hard'] and ((action=='Trash' and not r['soft'] and label=='') or (action=='File' and ((r['labels'] and label=='') or (not r['labels'] and label in snapshot['choices'])))),'Protected or invalid choice')
    return rows

def serve(db,snapshot):
    path='/'+secrets.token_urlsafe(30)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def reply(self,content,mime):
            self.send_response(200)
            self.send_header('Content-Type',mime+'; charset=utf-8')
            self.send_header('Content-Length',str(len(content)))
            self.send_header('Cache-Control','no-store')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers();self.wfile.write(content)
        def ok(self):return self.path==path and self.headers.get('Host')==host
        def do_GET(self):
            if not self.ok():return self.send_error(404)
            data=json.dumps([snapshot,get(db,'edits',{}),get(db,'rev'),bool(get(db,'approved'))]).replace('<',r'\u003c')
            self.reply(Path(__file__).with_name('threads.html').read_text().replace('DATA_HERE',data).encode(),'text/html')
        def do_POST(self):
            if not self.ok() or self.headers.get('Origin')!='http://'+host or self.headers.get('Content-Type')!='application/json':return self.send_error(403)
            try:
                size=int(self.headers['Content-Length']);require(0<size<8000000,'Invalid size')
                rev,edits,approve=json.loads(self.rfile.read(size))
                require(rev==get(db,'rev') and type(approve)==bool,'Stale review')
                validate(snapshot,edits)
                rev=secrets.token_hex(12)
                with db:
                    put(db,'edits',edits);put(db,'rev',rev)
                    put(db,'approved',fingerprint([snapshot,edits]) if approve else None)
            except (TypeError,RuntimeError,ValueError):return self.send_error(409)
            self.reply(json.dumps(rev).encode(),'application/json')
    with HTTPServer(('127.0.0.1',0),Handler) as server:
        host='127.0.0.1:'+str(server.server_port)
        url='http://'+host+path
        print(url,'· Local decisions only. Ctrl+C to close.')
        webbrowser.open(url);server.serve_forever()

def mark(db,key,value):
    with db:put(db,key,value)

def apply_one(db,api,r,action,name,choices,labels,blocked,senders,run):
    t=r['id'];key='tx/'+run+'/'+t
    log=get(db,key,{})
    if log.get('complete'):return 'already completed'
    group=getthread(api,t)
    if not group:return 'missing'
    if not log and group!=r['members']:return 'changed since review'
    if log:
        if [m['id'] for m in group]!=[m['id'] for m in r['members']]:return 'changed since review'
        for m,old in zip(group,r['members']):
            if m==old and m['id'] not in log['after']:continue
            if m!=dict(old,labels=log['after'].get(m['id'])):return 'changed or unconfirmed'
    hard,current=policy(group,labels,blocked,senders)
    if hard or (current and action=='Trash'):return 'protected'
    if action=='File':
        if name and labels.get(choices[name])!=name:return 'label changed'
        if not name and (not current or current!=r['labels']):return 'label changed'
        if name and current and not log:return 'label changed'
    if not log:
        log=dict(action=action,before={m['id']:m['labels'] for m in active(group)},after={})
        mark(db,key,log)
    for m in sorted(active(group),key=lambda x:'INBOX' in x['labels']):
        mid=m['id'];old=set(m['labels'])
        if mid in log['after']:continue
        body=None;op='trash'
        if action=='File':
            op='modify'
            body=dict(removeLabelIds=['INBOX','UNREAD'])
            if name:body['addLabelIds']=[choices[name]]
            if (not name or choices[name] in old) and not old&{'INBOX','UNREAD'}:continue
        log['pending']=mid;mark(db,key,log)
        result=api('messages/'+mid+'/'+op,post=True,body=body)
        if result.get('id')==mid and 'labelIds' not in result:
            result=api('messages/'+mid,dict(format='minimal',fields='id,labelIds'))
        require(result.get('id')==mid,'Unconfirmed write. Check Gmail before continuing.')
        after=set(result.get('labelIds',[]))
        require(('TRASH' in after) if action=='Trash' else ((not name or choices[name] in after) and not after&{'INBOX','UNREAD'} and (old&set(labels))<=after),'Unexpected Gmail result')
        log['after'][mid]=sorted(after);log.pop('pending',None);mark(db,key,log)
    log['complete']=True;mark(db,key,log)
    return 'completed'

def apply(db,snap,account,prefs,senders,action):
    edits=get(db,'edits',{});rows=validate(snap,edits)
    token=fingerprint([snap,edits])
    require(token==get(db,'approved'),'Save plan in the dashboard first.')
    work={t:l for t,(a,l) in edits.items() if a==action}
    members=[m for t in work for m in active(rows[t]['members'])]
    print(account,action,len(work),'conversations ·',len(members),'messages including',sum('SENT' in m['labels'] for m in members),'sent')
    if not work or input('Type '+action.upper()+' to proceed: ').strip()!=action.upper():return
    api=login(account,True);last=None;results=Counter()
    run=token+'/'+action
    mark(db,'last'+action,run)
    with Panel(len(work)) as panel:
        for t,name in work.items():
            if last is None or time.monotonic()-last>45:
                labels,blocked=catalog(api,prefs);last=time.monotonic()
            state=apply_one(db,api,rows[t],action,name,snap['choices'],labels,blocked,senders,run)
            results[state]+=1;panel.done+=1;panel.note=str(dict(results))
            if not panel.tty and panel.done%50==0:print(panel.done,dict(results))
    print('Conversation results',dict(results))

def undo(db,account,action):
    run=get(db,'last'+action)
    require(run,'No previous run')
    logs=[(k,json.loads(v)) for k,v in db.execute('select k,v from state where k like ?',('tx/'+run+'/%',))]
    print(account,'Undo last',action,'·',sum(len(l['after']) for k,l in logs),'confirmed changes')
    if input('Type RESTORE to proceed: ').strip()!='RESTORE':return
    api=login(account,True);results=Counter()
    for k,log in logs:
        if log.get('pending'):results['unconfirmed, check Gmail']+=1
        for mid,after in log['after'].items():
            if mid in log.get('undone',[]):continue
            x=api('messages/'+mid,dict(format='minimal',fields='id,labelIds'))
            if x.get('id')!=mid or sorted(x.get('labelIds',[]))!=after:results['changed']+=1;continue
            before=set(log['before'][mid])
            if action=='Trash':
                x=api('messages/'+mid+'/untrash',post=True)
                require(x.get('id')==mid and 'TRASH' not in x.get('labelIds',['TRASH']),'Unconfirmed restore')
            else:
                x=api('messages/'+mid+'/modify',post=True,body=dict(addLabelIds=sorted(before-set(after)),removeLabelIds=sorted(set(after)-before)))
                require(x.get('id')==mid and set(x.get('labelIds',[]))==before,'Check restored labels')
            log.setdefault('undone',[]).append(mid);mark(db,k,log);results['restored']+=1
    print(dict(results))

def account_for(base):
    snapshot=base/'inbox-snapshot.json'
    if snapshot.is_file():
        return json.loads(snapshot.read_text())['account']
    # Read only the beginning of the 0.5 report, which can be hundreds of MB.
    marker='const [title,summary,rows]=['
    with (base/'report.html').open(encoding='utf-8') as report:
        prefix=report.read(65536)
    require(marker in prefix,'Unrecognized report. Run the 0.5 scanner first.')
    account=json.JSONDecoder().raw_decode(prefix.split(marker,1)[1])[0]
    require(isinstance(account,str) and '@' in account,'Invalid report account')
    return account

def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group()
    for flag in ['discover','rescan','resume','apply','file','undo','undo-file']:group.add_argument('--'+flag,action='store_true')
    a=parser.parse_args()
    bases=sorted({p.parent for pattern in ('*/inbox-snapshot.json','*/report.html')
                  for p in ROOT.glob(pattern) if p.parent.name!='demo'})
    require(bases,'No MailAudit Inbox data found')
    if len(bases)>1:
        for n,b in enumerate(bases,1):print(n,b.name)
        i=int(input('Account folder number? '))-1;require(0<=i<len(bases),'Invalid account')
    else:i=0
    base=bases[i];account=account_for(base)
    with contextlib.ExitStack() as stack:
        for name in ('public-review.lock','scan.lock','inbox-ai.lock','inbox-edit.lock'):
            fcntl.flock(stack.enter_context((base/name).open('a')),fcntl.LOCK_EX|fcntl.LOCK_NB)
        path=ROOT/('protection-'+hashlib.sha256(account.encode()).hexdigest()[:20]+'.json')
        prefs=json.loads(path.read_text()) if path.exists() else {}
        senders={a.casefold() for a, in query(base/'sender-protection.sqlite','select address from senders',True)}
        prefs['protected']=senders
        db=stack.enter_context(contextlib.closing(sqlite3.connect(base/'threads8.sqlite')))
        db.executescript('create table if not exists state(k text primary key,v text);create table if not exists cache(t text primary key,data text);')
        require(get(db,'owner',account)==account,'Account mismatch')
        mark(db,'owner',account)
        if a.undo or a.undo_file:return undo(db,account,'Trash' if a.undo else 'File')
        if a.discover:
            import live_trash
            raw=login(account,write=False)
            def read_only(path,params):
                for n in range(9):
                    try:return raw(path,params)
                    except Retry as e:
                        wait=max(e.after,min(120,5*2**n))
                        print('Retrying read in',wait,'seconds');time.sleep(wait)
                raise RuntimeError('Gmail unavailable. Repeat --discover to reuse completed headers.')
            live=live_trash.sync(base,account,read_only,discovery.corpus,Panel)
            return discovery.serve(base,account,get(db,'snapshot'),live)
        if a.rescan or a.resume:scan(db,base,account,prefs,discovery.saved(base,account),a.resume)
        snap=get(db,'snapshot');require(snap and not get(db,'building'),'Run --rescan for a new scan or --resume after interruption')
        if a.apply or a.file:return apply(db,snap,account,prefs,senders,'Trash' if a.apply else 'File')
        serve(db,snap)
if __name__=='__main__':
    try:main()
    except BlockingIOError:sys.exit('Stop the other dashboard with Ctrl+C first.')
    except KeyboardInterrupt:print('Stopped. Check any interrupted conversation before continuing.')
    except Retry:sys.exit('Google interrupted the run. Check any partial conversation in Gmail and repeat the same command.')
    except (ValueError,RuntimeError,OSError,sqlite3.Error) as e:sys.exit(str(e))
