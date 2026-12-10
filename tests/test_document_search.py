import sqlite3
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import manual_index as m
from search_document import search_document

class DocumentSearchTests(unittest.TestCase):
    def test_document_scope_order_and_code(self):
        c=sqlite3.connect(":memory:")
        c.row_factory=sqlite3.Row
        c.executescript(m.SCHEMA)
        a,b="a"*64,"b"*64
        for doc in (a,b):
            c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(doc,doc+".pdf","JACK","1790G","Fixture",10,"1","2","3","hash",3,0,"test"))
        for doc,page,body in [(a,3,"E-013 encoder error"),(a,1,"E013 motor"),(a,2,"E13 different"),(b,1,"E-013 encoder error")]:
            c.execute("INSERT INTO page_fts VALUES(?,?,?,?,?)",(doc,page,body,m.codes(body),"text"))
        self.assertEqual([r["page"] for r in search_document(c,a,"E-013")["results"]],[1,3])
        self.assertEqual([r["page"] for r in search_document(c,a,"E013")["results"]],[1,3])
        self.assertEqual([r["page"] for r in search_document(c,a,"encoder")["results"]],[3])
        self.assertEqual(search_document(c,a,"unknown")["matched_pages"],0)
        with self.assertRaises(ValueError):search_document(c,"c"*64,"encoder")
        c.close()
