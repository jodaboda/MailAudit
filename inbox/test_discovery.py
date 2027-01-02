from pathlib import Path
import sqlite3,json,tempfile,unittest
import discovery as d,Files as f
from test_threads import message

def seed(base):
    with sqlite3.connect(base/'trash-full-sample.sqlite') as db:
        db.executescript("create table owner(account);insert into owner values('test');create table journal(mid,status,stamp)")
        db.executemany('insert into journal values(?,?,1)',[(str(i),'moved' if i<6 else 'restored') for i in range(7)])
    with sqlite3.connect(base/'index.sqlite') as db:
        db.execute('create table mail(id,data)')
        for i in range(9):
            m=[str(i),'a','2020-01-01','shop@test.org','Hi Sam, Weekend flash offers '+str(i),1,False,False,True,False,False,[]]
            db.execute('insert into mail values(?,?)',(str(i),json.dumps(m)))
    with sqlite3.connect(base/'full-sample.sqlite') as db:
        db.executescript("""create table mail(dt,sender,subject,draft,reason,action);
        insert into mail values('2020-01-01','shop@test.org','Hi Sam, Weekend flash offers 7',null,'Your saved rating','Keep')""")
class Discovery(unittest.TestCase):
    def test_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);seed(base)
            report=d.discover(base,'test',None,dict(ids=set(map(str,range(6))),extra={},stamp='test',fetched=0,usable=6))
            r=report['rows'][0]
            self.assertEqual(r[:7],['weekend flash offers',6,1,2,0,1,'shop@test.org'])
            d.store(base,'test',[[r[0],r[6]]])
            items=d.saved(base,'test')
            self.assertIsNotNone(d.matches('Weekend FLASH OFFERS 212',r[6],items))
            self.assertIsNone(d.matches('Weekend flash offers','else@example.org',items))
            self.assertRaises(RuntimeError,d.saved,base,'other')
    def test_overrides(self):
        def decision(sub,flags):
            x=message('1',flags,'shop@test.org',sub)
            g=f.getthread(lambda *args:dict(id='ab',messages=[x]),'ab')
            return f.describe('ab',g,{'I':'INFO'},set(),[['flash offers','']],{},None)
        self.assertEqual(decision('Flash offers',['INBOX'])['suggest'],'Trash')
        self.assertEqual(decision('Flash offers receipt',['INBOX'])['suggest'],'File')
        self.assertEqual(decision('Flash offers',['INBOX','I'])['label'],'')
        for l in ['IMPORTANT','STARRED']:
            self.assertTrue(decision('Flash offers',['INBOX',l])['hard'])
    def test_segments(self):
        p=d.grams('Hey James, your July 13 flash offers expire 345123 ABC42')
        self.assertIn('flash offers expire',p)
        for x in ['james','july','13','abc42','345123']:self.assertFalse(any(x in v for v in p))
if __name__=='__main__':unittest.main()
