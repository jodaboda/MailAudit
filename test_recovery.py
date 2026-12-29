import importlib.util,sqlite3,json,time,tempfile,threading,requests
spec=importlib.util.spec_from_file_location("mailaudit","MailAudit-0.5.py")
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
from unittest.mock import patch
with tempfile.TemporaryDirectory() as d:
 db=sqlite3.connect(d+'/index.sqlite')
 db.execute('create table mail(id text primary key,data text)')
 def message(i):return dict(id=str(i),threadId=str(i),payload={'headers':[dict(name='From',value='sender@example.org')]})
 for i in range(600):
    db.execute('insert into mail values(?,?)',(str(i),json.dumps(m.parse(message(i),set()))))
 db.commit()
 mode=True
 calls=[]
 def fetch(path,**data):
    if path=='messages':
        if 'q' in data:return {'messages':[{'id':'700'}]}
        start=int(data['pageToken'] or 0)
        return {'messages':[dict(id=str(i)) for i in range(start,start+500)],'nextPageToken':str(start+500) if start<500 else None}
    i=int(path.split('/')[1])
    calls.append(i)
    assert i>=600 and data['format']=='metadata'
    time.sleep(.002)
    if mode and i==683:raise KeyboardInterrupt
    if i==890:return None
    return message(i)
 try:m.scan(db,fetch,0,set())
 except KeyboardInterrupt:pass
 db.close()
 db=sqlite3.connect(d+'/index.sqlite')
 cached={int(k) for k, in db.execute('select id from mail')}
 assert 660<len(cached)<700
 mode=False
 calls.clear()
 rows=m.scan(db,fetch,0,set())
 assert set(calls)==set(range(1000))-cached
 assert len(rows)==999 and all(r[2]=='Unknown' for r in rows)
 assert [r[0] for r in rows if 'File / media' in r[10]]==['700']
 print('Checkpoint recovery passed')
class Fake:
 token='k'
 def before_request(self,req,method,url,headers):assert method=='GET'
 def refresh(self,req):self.token='k2'
def response(status,d):
 r=requests.Response()
 r.status_code=status
 r._content=json.dumps(d).encode()
 return r
with patch.object(requests.Session,'get',side_effect=[response(200,dict(emailAddress='test',messagesTotal=13)),response(401,{}),response(429,{}),response(200,{'id':'ok'})]):
 c=Fake()
 g=m.connect(c,'test')
 assert g('messages/ok')['id']=='ok' and c.token=='k2'
 print('Auth refresh and retry passed')
from collections import Counter
calls=Counter()
def test(path,**kw):
 if path=='messages':return {} if kw.get('q') else {'messages':[dict(id=str(i)) for i in range(50)]}
 k=int(path.split('/')[1])
 calls[k]+=1
 if (k==1 and calls[k]<=1) or (k==2 and calls[k]<=2) or (k==3 and calls[k]<=4):raise m.MessageRejected()
 return message(k)
db=sqlite3.connect(':memory:')
db.execute('create table mail(id text primary key,data text)')
stats={}
assert len(m.scan(db,test,0,set(),stats=stats))==49
assert stats==dict(unavailable=0,rejected=1,listed=50)
assert calls[1]==2 and calls[2]==3 and calls[3]==4
assert len(m.scan(db,test,0,set(),stats=stats))==50
assert sum(calls.values())==57 and not db.execute('select * from failed_fetch').fetchall()
with patch.object(requests.Session,'get',side_effect=[response(200,dict(emailAddress='test',messagesTotal=13)),response(400,{})]):
 g=m.connect(Fake(),'test')
 try:g('messages/problem')
 except m.MessageRejected:pass
 else:raise AssertionError
print('400 recovery tests passed')
