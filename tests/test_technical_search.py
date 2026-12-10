import sqlite3
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import manual_index as m
import search_technical as t

class TechnicalSearchTests(unittest.TestCase):
    def test_synonyms_and_exact_codes(self):
        c=sqlite3.connect(":memory:")
        c.row_factory=sqlite3.Row
        c.executescript(m.SCHEMA)
        for id,brand,body in [("a","JUKI","function setting E-013"),("b","JACK","parameter E013"),("c","JUKI","E13 other")]:
            c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(id,id+".pdf",brand,"TEST","Test",10,"1","2","3","hash",1,0,"test"))
            c.execute("INSERT INTO page_fts VALUES(?,?,?,?,?)",(id,1,body,m.codes(body),"text"))
        self.assertEqual([r["id"] for r in t.search(c,"parameter","JUKI")["results"]],["a"])
        self.assertEqual([r["id"] for r in t.search(c,"E013","JUKI")["results"]],["a"])
        self.assertEqual(t.search(c,"E013","JUKI")["expanded"],[])
        c.close()
