import sqlite3
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import manual_index as m
import search_technical as t
from search_document import search_document
from reference_assistant import plan

class MultilingualTests(unittest.TestCase):
    def test_assistant_cjk_and_thai(self):
        self.assertEqual(plan("请检查编码器故障","reference"),("reference","编码器"))
        self.assertEqual(plan("ตรวจสอบเอนโค้ดเดอร์","reference"),("reference","เอนโค้ดเดอร์"))

    def test_cross_language_scope_and_exact_code(self):
        with sqlite3.connect(":memory:") as c:
            c.row_factory=sqlite3.Row
            c.executescript(m.SCHEMA)
            a,b="a"*64,"b"*64
            for doc,brand in [(a,"JUKI"),(b,"JACK")]:
                c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(doc,doc+".pdf",brand,"TEST","Fixture",10,"1","2","3","hash",3,0,"test"))
            for doc,page,body in [(a,1,"encoder E-013"),(a,2,"E13"),(b,1,"encoder")]:
                c.execute("INSERT INTO page_fts VALUES(?,?,?,?,?)",(doc,page,body,m.codes(body),"text"))
            for q in ["编码器","エンコーダ","เอนโค้ดเดอร์","encoder","bộ mã hóa","enkoder"]:
                rows=search_document(c,a,q)["results"]
                self.assertEqual([r["page"] for r in rows],[1])
                self.assertEqual(rows[0]["matched_query"],"encoder")
                self.assertEqual([r["id"] for r in t.search(c,q,"JUKI")["results"]],[a])
            self.assertEqual([r["page"] for r in search_document(c,a,"E013")["results"]],[1])
            self.assertEqual(t.variants("E013"),[])
