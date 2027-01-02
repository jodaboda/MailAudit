import unittest,tempfile
from pathlib import Path
from unittest.mock import patch
from test_discovery import seed
import discovery as d,live_trash as lt,Files as f

class TrashTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.base=Path(temp.name);seed(self.base)
        self.passes=0;self.fetched=[]
    def api(self,path,params):
        if path=='messages':
            self.assertEqual(params['includeSpamTrash'],'true')
            self.assertEqual(params['labelIds'],'TRASH')
            if 'pageToken' not in params:
                self.passes+=1
                return {'messages':[dict(id=m) for m in ['1','2','7','a']],'nextPageToken':'next'}
            self.assertEqual(params['pageToken'],'next')
            return {'messages':[dict(id=m) for m in (['a','3'] if self.passes==1 else ['a','b','c'])]}
        self.assertEqual(params['format'],'metadata')
        self.assertNotIn('body',params['fields'])
        m=path.split('/')[-1];self.fetched.append(m)
        return dict(id=m,labelIds=['TRASH'],payload={'headers':[dict(name='From',value='Shop <shop@test.org>'),dict(name='Subject',value='Weekend flash offers' if m!='c' else '')]})
    def test_membership(self):
        live=lt.sync(self.base,'test',self.api,d.corpus,f.Panel)
        self.assertEqual(live['ids'],{'1','2','7','a','b','c'})
        self.assertEqual(self.passes,3)
        self.assertEqual(self.fetched,['a','b','c'])
        self.assertEqual(live['usable'],5)
        report=d.discover(self.base,'test',None,live)
        self.assertEqual(report['moved'],6)
        self.assertEqual(report['outside'],4)
        self.assertEqual(report['conflicts'],1)
        self.assertEqual(report['rows'][0][1],5)
        again=lt.sync(self.base,'test',self.api,d.corpus,f.Panel)
        self.assertEqual(again['fetched'],0)
        self.assertEqual(again['ids'],live['ids'])
    def test_empty(self):
        data=lt.sync(self.base,'test',lambda *a:dict(resultSizeEstimate=0),d.corpus,f.Panel)
        report=d.discover(self.base,'test',None,data)
        self.assertEqual(report['rows'],[])
        self.assertEqual(report['moved'],0)
    def test_no_fallback(self):
        with self.assertRaises(RuntimeError):lt.listing(lambda *a:{})
        with self.assertRaises(RuntimeError):lt.listing(lambda *a:dict(messages=[dict(id='abc')],nextPageToken='x'))
    def test_cli(self):
        import json,sys
        (self.base/'inbox-snapshot.json').write_text(json.dumps({'account':'test'}))
        with patch.object(f,'ROOT',self.base.parent),patch.object(f,'login',return_value=self.api) as login,patch.object(d,'serve') as serve,patch.object(sys,'argv',['Files.py','--discover']):
            f.main()
            login.assert_called_once_with('test',write=False)
            self.assertEqual(serve.call_args.args[-1]['ids'],{'1','2','7','a','b','c'})
if __name__=='__main__':unittest.main()
