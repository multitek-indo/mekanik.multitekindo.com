import sys
from pathlib import Path
from contextlib import closing
import sqlite3
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import restricted_access as a

class RestrictedTest(unittest.TestCase):
    def test_keyword_and_manual_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            live=Path(d)/"manuals.sqlite"
            with closing(sqlite3.connect(live)) as c:
                c.executescript("CREATE TABLE docs(id,sha,brand,model,title,pages,missing,config); CREATE VIRTUAL TABLE page_fts USING fts5(doc_id UNINDEXED,body);")
                for n,body,missing in ((1,"Replace U17 diode",0),(2,"U170 setting",0),(3,"No text",1)):
                    k=str(n)*64
                    c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?)",(k,k,"JACK","A4","Manual "+str(n),3,missing,"ocr-v1"))
                    c.execute("INSERT INTO page_fts VALUES(?,?)",(k,body))
                c.commit()
            stage=Path(d)/"stage";work=Path(d)/"work"
            x=a.handle(live,stage,work,"list",{})
            self.assertEqual(x["locked"],3)
            a.handle(live,stage,work,"classify",{"keywords":["U17"],"confirmed":True})
            x=a.handle(live,stage,work,"list",{})
            self.assertEqual(x["locked"],2)
            self.assertEqual(x["rows"][0]["reasons"],["Keyword"])
            self.assertEqual(x["rows"][1]["reasons"],[])
            from unittest.mock import patch
            with patch.dict("os.environ",{"MTK_PUBLIC_SEARCH":"1"}),closing(a.open_index(live)) as c:
                a.prepare_public_search(c,live)
                self.assertEqual([r[0] for r in c.execute("SELECT id FROM mtk_public_docs")],["2"*64])
            a.handle(live,stage,work,"document",{"source":"live","id":"2"*64,"sha":"2"*64,"operation":"lock","confirmed":True})
            self.assertEqual(a.handle(live,stage,work,"list",{})["locked"],3)
    def test_account_hash_and_revoke(self):
        with tempfile.TemporaryDirectory() as d:
            live=Path(d)/"manuals.sqlite"
            a.handle(live,live.with_name("stage"),live.with_name("work"),"account",{"username":"tech01","password":"long-password-123","operation":"create","confirmed":True})
            data=a.load(live.with_name("member-accounts.json"),{})
            self.assertNotIn("long-password-123",str(data))
            version=data["users"]["tech01"]["version"]
            a.handle(live,live.with_name("stage"),live.with_name("work"),"account",{"username":"tech01","operation":"disable","confirmed":True})
            data=a.load(live.with_name("member-accounts.json"),{})
            self.assertFalse(data["users"]["tech01"]["active"])
            self.assertNotEqual(data["users"]["tech01"]["version"],version)

    def test_public_search_excludes_locked_before_limit(self):
        import manual_index as m
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            live=Path(d)/"manuals.sqlite"
            with closing(sqlite3.connect(live)) as c:
                c.executescript(m.SCHEMA)
                for n,title in ((1,"A locked"),(2,"Z public")):
                    k=str(n)*64
                    c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(k,title+".pdf","JACK","A4",title,1,"1","1","1",k,40,0,"ocr-v1"))
                    for page in range(1,41):
                        c.execute("INSERT INTO page_fts VALUES(?,?,?,?,?)",(k,page,"encoder "+("resistor" if n==1 else "setting"),"","text"))
                c.commit()
            a.handle(live,live.with_name("stage"),live.with_name("work"),"classify",{"keywords":["resistor"],"confirmed":True})
            with patch.dict("os.environ",{"MTK_PUBLIC_SEARCH":"1"}),closing(m.connect_read(live)) as c:
                a.prepare_public_search(c,live)
                rows=m.search(c,"encoder","JACK")["results"]
                self.assertEqual(len(rows),30)
                self.assertTrue(all(r["id"]=="2"*64 for r in rows))
