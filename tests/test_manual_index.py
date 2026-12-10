import importlib.util
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
import sqlite3
from unittest.mock import patch

spec=importlib.util.spec_from_file_location("manual_index",Path(__file__).resolve().parents[1]/"scripts/manual_index.py")
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class IndexTests(unittest.TestCase):
    def test_code_and_brand(self):
        c=sqlite3.connect(":memory:")
        c.row_factory=sqlite3.Row
        c.executescript(m.SCHEMA)
        for id,brand,body in [("a","JACK","E-07 motor test"),("b","JACK","E007 different"),("c","JUKI","E07 other brand")]:
            c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(id,id+".pdf",brand,"A4B","Fixture",10,"1","2","3","hash",1,0,"test"))
            c.execute("INSERT INTO page_fts VALUES(?,?,?,?,?)",(id,3,body,m.codes(body),"text"))
        self.assertEqual([r["id"] for r in m.search(c,"E07","JACK")["results"]],["a"])
        self.assertEqual(m.search(c,"E-07","JACK")["results"][0]["page"],3)
        self.assertEqual(m.search(c,"E07","JACK","wrong")["results"],[])
        self.assertEqual(len(m.search(c,"motor test","JACK")["results"]),1)
        c.close()
    def test_recursive_and_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for rel in ["1790-dy.pdf","BROTHER/manual.pdf","JACK/A4B/deep/manual.PDF","SOFTWARE/hidden.pdf","JACK/test.exe"]:
                p=root/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b"%PDF-1.4\nfixture")
            self.assertEqual(set(m.candidates(root)),{"1790-dy.pdf","BROTHER/manual.pdf","JACK/A4B/deep/manual.PDF"})
            with self.assertRaises(ValueError):m.safe_path(root,"SOFTWARE/hidden.pdf")
            with self.assertRaises(ValueError):m.safe_path(root,"../secret.pdf")
    def test_review_build_and_changed(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"MANUAL BOOK";root.mkdir()
            p=root/"manual.pdf";p.write_bytes(b"%PDF-1.4\nfixture")
            (root/"not-approved.pdf").write_bytes(b"%PDF-1.4\nother")
            review=Path(d)/"review.json";db=Path(d)/"private/index.sqlite"
            m.inventory(root,review)
            data=json.loads(review.read_text())
            for row in data["documents"]:
                row["approved"]=row["path"]=="manual.pdf"
            review.write_text(json.dumps(data))
            with patch.object(m.shutil,"which",return_value="/fake"),patch.object(m,"extract",return_value=iter([(1,"E-07 fixture","text")])):
                result=m.build(root,review,db)
            self.assertEqual(result["documents"],1)
            with closing(m.connect_read(db)) as c:
                doc=m.catalog(c)["documents"][0]
                self.assertNotIn("rel",doc)
                self.assertEqual(m.resolve(c,root,doc["id"])["path"],str(p))
                p.write_bytes(b"%PDF-1.4\nchanged")
                with self.assertRaises(ValueError):m.resolve(c,root,doc["id"])
