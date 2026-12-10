import hashlib
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import manual_index as m
import technical_reviews as r

class ReviewTests(unittest.TestCase):
    def test_review_revision_scope_and_revoke(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"source";root.mkdir()
            live=Path(d)/"manuals.sqlite"
            pdf=root/"a.pdf";pdf.write_bytes(b"%PDF-1.4\nfixture")
            sha=m.digest(pdf);id=hashlib.sha256(b"a.pdf").hexdigest()
            with closing(sqlite3.connect(live)) as c:
                c.executescript(m.SCHEMA)
                c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(id,"a.pdf","JACK","TEST","Test",*m.signature(pdf.stat()),sha,1,0,"test"))
                c.commit()
            data={"id":id,"sha":sha,"page":1,"mode":"errors","fields":{"error":"E-013","description":"Encoder fault"},"confirmed":True}
            with self.assertRaises(ValueError):
                r.save(live,root,{**data,"confirmed":False})
            with self.assertRaises(ValueError):
                r.save(live,root,{**data,"page":2})
            r.save(live,root,data)
            with closing(m.connect_read(live)) as c:
                self.assertEqual(len(r.find(c,live,root,"errors","JACK","TEST",["E013"])),1)
                self.assertEqual(r.find(c,live,root,"errors","JACK","TEST",["E13"]),[])
                self.assertEqual(r.find(c,live,root,"errors","JUKI","",["E013"]),[])
                self.assertEqual(r.find(c,live,root,"errors","JACK","OTHER",["E013"]),[])
                self.assertTrue(r.revoke(live,{"id":id,"sha":sha,"page":1,"mode":"errors","code":"E013","confirmed":True})["revoked"])
                self.assertEqual(r.find(c,live,root,"errors","JACK","",["E013"]),[])
                r.save(live,root,data)
                pdf.write_bytes(b"%PDF-1.4\nchanged")
                self.assertEqual(r.find(c,live,root,"errors","JACK","",["E013"]),[])
    def test_field_allowlist(self):
        with self.assertRaises(ValueError):
            r.clean("parameters",{"parameter":"1","description":"Speed","action":"invalid"})
        self.assertEqual(r.clean("parameters",{"parameter":"1","description":"Speed","default":""}),{"parameter":"1","description":"Speed"})
