import unittest,sqlite3,copy
import Files as f
def message(mid,labels,addr='alerts@example.org',subject='Price alert'):
    return dict(id=mid,threadId='ab',labelIds=labels,internalDate='1700000000000',payload={'headers':[dict(name='From',value=addr),dict(name='Subject',value=subject)]})
def memory():
    db=sqlite3.connect(':memory:')
    db.execute('create table state(k text primary key,v text)')
    return db
class Tests(unittest.TestCase):
    def setUp(self):
        self.db=memory()
        self.g=[message('1',['INBOX','UNREAD']),message('2',['SENT'],'me@example.com'),message('3',['UNREAD']),message('4',['TRASH'])]
        self.ops=[]
        self.r=self.read()
    def api(self,path,params=None,post=False,body=None):
        if path=='threads/ab':return dict(id='ab',messages=self.g)
        m=next(x for x in self.g if x['id']==path.split('/')[1])
        if post:
            self.ops.append(path)
            if body:m['labelIds']=sorted((set(m['labelIds'])|set(body.get('addLabelIds',[])))-set(body['removeLabelIds']))
            else:m['labelIds']=['TRASH']
        return m
    def read(self):
        return f.describe('ab',f.getthread(self.api,'ab'),{'L':'Old','F':'Projects','I':'INFO'},set(),set(),{},self.api)
    def change(self,a='Trash'):
        return f.apply_one(self.db,self.api,self.r,a,'' if self.r['labels'] else 'INFO',{'INFO':'I'},{'I':'INFO','L':'Old','F':'Projects'},set(),set(),'test')
    def test_public_report(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'report.html').write_text('const [title,summary,rows]=["person@example.org","",[]]')
            self.assertEqual(f.account_for(root),'person@example.org')
    def test_public_protections(self):
        g=f.getthread(self.api,'ab')
        self.assertTrue(f.policy(g,{},set(),{'alerts@example.org'})[0])
        g[0]['labels'].append('P')
        self.assertTrue(f.policy(g,{'P':'Private'},{'P'})[0])
    def test_trash(self):
        self.assertEqual(self.r['suggest'],'Trash')
        self.assertEqual(self.change(),'completed')
        self.assertEqual(set(self.ops),{'messages/'+x+'/trash' for x in '123'})
        self.assertEqual(self.change(),'already completed')
    def test_file(self):
        self.change('File')
        self.assertEqual([x['labelIds'] for x in self.g],[['I'],['I','SENT'],['I'],['TRASH']])
    def test_missing(self):
        self.g.append(message('5',['INBOX']))
        self.assertEqual(self.change(),'changed since review');self.assertFalse(self.ops)
    def test_protect(self):
        for label in ['STARRED','IMPORTANT']:
            self.g[-1]['labelIds']=[label];self.r=self.read()
            self.assertTrue(self.r['hard'])
            self.assertEqual(self.change(),'protected')
        self.assertFalse(self.ops)
    def test_labeled(self):
        self.g[2]['labelIds']=['F','L','UNREAD']
        self.r=self.read()
        self.assertEqual(f.defaults([self.r]),{'ab':['File','']})
        self.assertEqual(self.change(),'protected')
        self.assertEqual(self.change('File'),'completed')
        self.assertEqual([m['labelIds'] for m in self.g],[[],['SENT'],['F','L'],['TRASH']])
    def test_overrides(self):
        for flag in ['STARRED','IMPORTANT']:
            self.g[0]['labelIds']=['INBOX','L','UNREAD']
            self.g[1]['labelIds']=['SENT']
            self.r=self.read()
            self.g[1]['labelIds'].append(flag)
            self.assertEqual(self.change('File'),'changed since review')
            self.r=self.read()
            self.assertFalse(f.defaults([self.r]))
            self.assertEqual(self.change('File'),'protected')
            self.assertFalse(self.ops)
    def test_unlabeled(self):
        self.g=[message('a',['INBOX'],'a@test.com','Your receipt')]
        self.r=self.read()
        self.assertEqual(self.r['suggest'],'File')
        self.assertFalse(self.r['hard'] or self.r['soft'])
        self.assertEqual(self.change(),'completed')
    def test_oneway(self):
        self.g=[message(i,['INBOX'],'x@test.com','Reminder') for i in '12']
        self.assertEqual(self.read()['suggest'],'Trash')
        self.g[1]['labelIds'].append('SENT')
        self.assertEqual(self.read()['suggest'],'File')
        self.g[1]=message('2',['INBOX'],'y@test.com','Re: Reminder')
        self.assertEqual(self.read()['suggest'],'File')
    def test_charity(self):
        for s in ['Thank you for your donation','Contribution acknowledgement','Donation receipt']:
            self.g=[message('1',['INBOX'],'giving@example.org',s)]
            self.assertEqual(self.read()['suggest'],'File')
        self.g=[message('1',['INBOX'],'giving@example.org','Price alert')]
        self.assertEqual(self.read()['suggest'],'Trash')
    def test_seven(self):
        from unittest.mock import patch
        for s in f.SEVEN:
            self.g=[message('1',['INBOX'],'news@test.com',s.upper())]
            with patch.object(f.rules,'age',return_value=6):self.assertNotEqual(self.read()['suggest'],'Trash')
            with patch.object(f.rules,'age',return_value=7):self.assertEqual(self.read()['suggest'],'Trash')
    def test_soft(self):
        self.g[2]=message('3',['L'],subject='Your receipt')
        self.r=self.read()
        self.assertEqual(self.change(),'protected')
        self.assertEqual(self.change('File'),'completed')
    def test_rules(self):
        for s in ['Account auto-reload successful','Someone you know has joined','Price Alert']:
            self.assertEqual(f.hit(dict(addr='a@test.com',sub=s))[1],7)
        self.assertFalse(f.hit(dict(addr='alerts@example.org.evil',sub='RE: Reservation')))
    def test_failure(self):
        self.g[2]=message('3',['INBOX'],subject="Mobile deposit wasn't successful")
        self.assertEqual(self.read()['suggest'],'Review')
    def test_rescan(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        self.db.execute('create table cache(t text primary key,data text)')
        seen=[]
        def api(path,params=None):
            if path=='labels':return dict(labels=[dict(id='F',name='FRIENDS & FAMILY',type='user'),dict(id='I',name='INFO',type='user')])
            if path=='messages':return dict(messages=[dict(threadId=t) for t in ['ab','ab','cd']])
            seen.append(path)
            if path=='threads/cd':
                if len(seen)==2:raise KeyboardInterrupt()
                return dict(id='cd',messages=[dict(message('9',['INBOX','STARRED']),threadId='cd')])
            return self.api(path,params)
        with tempfile.TemporaryDirectory() as root,patch.object(f,'login',return_value=api):
            args=(self.db,Path(root),'me@example.com',dict(fixed=['F'],selected=[]),set())
            with self.assertRaises(KeyboardInterrupt):f.scan(*args,False)
            f.scan(*args,True)
            self.assertEqual(seen,['threads/ab','threads/cd','threads/cd'])
            self.assertEqual(len(f.get(self.db,'snapshot')['rows']),2)
if __name__=='__main__':unittest.main()
