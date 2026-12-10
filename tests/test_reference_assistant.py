from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import reference_assistant as a
import manual_index as m

class ReferenceAssistantTests(unittest.TestCase):
    def test_exact_code_and_parameter(self):
        self.assertEqual(a.plan("Apa arti error E-013?","auto"),("errors","e-013"))
        self.assertEqual(a.plan("Apa fungsi parameter 71?","auto"),("parameters","71"))
        self.assertEqual(a.plan("bagaimana mengatasi motor macet","auto"),("reference","motor macet"))
    def test_no_generic_or_ambiguous_query(self):
        for q in ("tolong jelaskan","E-013 atau E-014"):
            with self.assertRaises(ValueError):
                a.plan(q,"auto")
        with self.assertRaises(ValueError):
            a.plan("encoder","invalid")
    def test_source_bound_retrieval(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);pdf=root/"manual.pdf";pdf.write_bytes(b"%PDF-1.4\nfixture")
            live=root/"manuals.sqlite";id=hashlib.sha256(b"manual.pdf").hexdigest()
            with closing(sqlite3.connect(live)) as c:
                c.executescript(m.SCHEMA)
                c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(id,"manual.pdf","JACK","1790G","Test",*m.signature(pdf.stat()),m.digest(pdf),1,0,"test"))
                text="E-013 Encoder error"
                c.execute("INSERT INTO page_fts VALUES(?,?,?,?,?)",(id,1,text,m.codes(text),"text"))
                c.commit()
            with closing(m.connect_read(live)) as c:
                result=a.answer(c,live,root,"Apa arti E-013?","JACK","1790G","auto")
                self.assertEqual(len(result["results"]),1)
                self.assertEqual(result["results"][0]["verification"],"unverified")
                self.assertEqual(a.answer(c,live,root,"E-13","JACK","1790G","auto")["results"],[])
                self.assertEqual(a.answer(c,live,root,"E-013","JACK","OTHER","auto")["results"],[])
                pdf.write_bytes(b"%PDF-1.4\nmodified")
                self.assertEqual(a.answer(c,live,root,"E-013","JACK","1790G","auto")["results"],[])
