"""Local ranking using the verified live Trash listing."""
import json,sqlite3,contextlib,re,unicodedata,math,os,secrets,webbrowser
from collections import Counter,defaultdict
from pathlib import Path
from http.server import HTTPServer,BaseHTTPRequestHandler

PRIVATE='approved-phrases.json'
def read(path):
    return contextlib.closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True))

def terms(s):
    s=unicodedata.normalize('NFKC',s).casefold()
    s=re.sub(r'(?:https?://|www\.)\S+|\S+@\S+|\b\w*\d\w*\b|\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b',' | ',s)
    s=re.sub(r'^\s*(?:(?:re|fw|fwd)\s*:\s*)+','',s)
    s=re.sub(r'^\s*(?:hi|dear|hello|hey)\s+\w+\b[,!: ]*','',s)
    return re.findall(r"[a-z]+(?:'[a-z]+)?|\|",s)

STOP=set('a an the is be has been are was were of to or and on you your we our it in at with for by as this from i my just now have here that can us do about'.split())
def grams(s):
    words=terms(s);out=set()
    for i,w in enumerate(words):
        if w=='|':continue
        good=w not in STOP and len(w)>2
        for j in range(i+1,min(i+6,len(words))):
            v=words[j]
            if v=='|':break
            good=good or (v not in STOP and len(v)>2)
            if good and v not in {'a','an','the','of','and','your','to','for','in','at','on'}:
                out.add(' '.join(words[i:j+1]))
    return out

def saved(base,account):
    path=base/PRIVATE
    if not path.exists():return []
    d=json.loads(path.read_text())
    if d['account']!=account:raise RuntimeError('Phrase account mismatch')
    return d['rules']

def store(base,account,values):
    tmp=base/(PRIVATE+'.tmp')
    tmp.write_text(json.dumps(dict(account=account,rules=values),indent=2))
    os.replace(tmp,base/PRIVATE)

def matches(sub,addr,approved):
    if not approved:return None
    found=grams(sub)
    return next((phrase for phrase,sender in approved if (not sender or sender==addr.casefold()) and phrase in found),None)

def evidence(base,account):
    moved=set();undo=set();rated=set();kept=set()
    for path in sorted([*base.glob('trash-full-*.sqlite'),*base.glob('public-trash.sqlite')]):
        with read(path) as db:
            if db.execute('select account from owner').fetchall()!=[(account,)]:raise RuntimeError('Trash journal account mismatch')
            for mid,status in db.execute('select mid,status from journal'):
                if status=='moved':moved.add(mid)
                elif status in ('restored','undone'):undo.add(mid)
    for path in base.glob('full-*.sqlite'):
        with read(path) as db:
            for date,addr,subject in db.execute("""select dt,sender,subject from mail where
                (reason='Your saved rating' and action in ('Keep','Archive')) or draft in ('Keep','Archive')"""):
                rated.add((date,addr.casefold(),subject))
    for name in ('inbox-edit.sqlite','inbox4-edit.sqlite','inbox5-edit.sqlite','inbox6-edit.sqlite'):
        path=base/name
        if not path.exists():continue
        with read(path) as db:
            if db.execute("select v from settings where k='owner'").fetchone()!=(account,):continue
            kept.update(m for m,a in db.execute('select mid,choice from edits') if a=='Keep' or a.startswith('File '))
    return moved-undo,kept,rated

def corpus(base):
    if not (base/'index.sqlite').is_file():return
    with read(base/'index.sqlite') as db:
        for mid,data in db.execute('select id,data from mail'):
            m=json.loads(data)
            if len(m)<12 or mid!=m[0] or not m[4]:continue
            yield mid,m[2],m[3].strip().casefold(),m[4],m[11]

def discover(base,account,snapshot,trash):
    journal,kept,rated=evidence(base,account)
    moved=trash['ids']
    def subjects():
        for row in corpus(base):
            if row[3].strip() and row[0] not in trash['extra']:yield row
        yield from trash['extra'].values()
    counts=Counter();index={};ambiguous=set()
    print('Reading local subjects ·',len(moved),'current Trash messages')
    for mid,date,addr,sub,labels in subjects():
        key=(date,addr,sub)
        if key in rated:
            if key in index:ambiguous.add(key)
            index[key]=mid
        if mid in moved:counts.update(grams(sub))
    kept.update(index[k] for k in index.keys()-ambiguous)
    conflicts=kept&moved
    kept-=conflicts
    candidates={p for p,v in counts.items() if v>=3}
    del counts
    print(len(candidates),'repeated phrases · comparing other mail')
    info={}
    for mid,date,addr,sub,labels in subjects():
        part=1 if mid in kept else 0 if mid in moved else 2
        if part==2 and set(labels)&{'TRASH','SPAM','DRAFT','SENT'}:continue
        for p in grams(sub)&candidates:
            if p not in info:info[p]=[0,0,0,0,set(),[[],[],[]]]
            d=info[p];d[part]+=1
            if part==0:d[4].add(addr)
            if len(d[5][part])<3:d[5][part].append([addr,sub[:200]])
    current=defaultdict(list)
    if snapshot:
        for r in snapshot['rows']:
            if r['hard'] or r['labels']:continue
            seen=set()
            for m in r['members']:
                if m['id'] not in moved and 'INBOX' in m['labels'] and 'TRASH' not in m['labels'] and 'SENT' not in m['labels']:
                    seen.update(grams(m['sub'])&candidates)
            for p in seen:
                if p in info:
                    info[p][3]+=1
                    if len(current[p])<4:current[p].append([r['sender'],r['subject'][:200]])
    rank=[]
    for p,(n,k,u,live,senders,examples) in info.items():
        if n<3:continue
        score=math.log1p(n)*((n+1)/(n+k+u+5))**2*(1+math.log1p(live))*(1+.12*min(5,len(senders)))/(1+5*k)
        rank.append((score,p,[p,n,k,u,live,len(senders),next(iter(senders)) if len(senders)==1 else '',examples,current[p]]))
    rank.sort(key=lambda x:(-x[0],-len(x[1]),x[1]))
    out=[];seen=set()
    for _,p,row in rank:
        key=tuple(row[1:7])
        if (key,p) in seen:continue
        out.append(row)
        for shorter in grams(p):seen.add((key,shorter))
        if len(out)>=2500:break
    print(len(out),'ranked phrases ready')
    return dict(rows=out,account=account,stamp=snapshot['stamp'] if snapshot else '',moved=len(moved),verified=trash['stamp'],fetched=trash['fetched'],usable=trash['usable'],outside=len(moved-journal),conflicts=len(conflicts),saved=saved(base,account))

def serve(base,account,snapshot,trash):
    report=discover(base,account,snapshot,trash)
    allowed={(r[0],a) for r in report['rows'] for a in ('',r[6])}
    route='/'+secrets.token_urlsafe(28)
    class H(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def valid(self):return self.path==route and self.headers.get('Host')==host
        def send(self,body,kind):
            self.send_response(200);self.send_header('Content-Type',kind+'; charset=utf-8')
            self.send_header('Cache-Control','no-store');self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        def do_GET(self):
            if not self.valid():return self.send_error(404)
            report['saved']=saved(base,account)
            self.send(Path(__file__).with_name('discover.html').read_text().replace('DATA_HERE',json.dumps(report).replace('<',r'\u003c')).encode(),'text/html')
        def do_POST(self):
            if not self.valid() or self.headers.get('Origin')!='http://'+host or self.headers.get('Content-Type')!='application/json':return self.send_error(403)
            try:
                n=int(self.headers['Content-Length'])
                if not 0<n<10000:raise ValueError()
                phrase,sender,add=json.loads(self.rfile.read(n))
                items=saved(base,account);item=[phrase,sender]
                if type(add)!=bool or (add and (phrase,sender) not in allowed):raise ValueError()
                if not add and item in items:items.remove(item)
                if add and item not in items:items.append(item)
                store(base,account,items)
                self.send(json.dumps(items).encode(),'application/json')
            except (ValueError,TypeError):self.send_error(400)
    with HTTPServer(('127.0.0.1',0),H) as server:
        host='127.0.0.1:'+str(server.server_port);url='http://'+host+route
        print(url,'· Local rule discovery only · Ctrl+C to close');webbrowser.open(url);server.serve_forever()
