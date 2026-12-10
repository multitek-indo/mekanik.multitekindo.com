import sqlite3
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import manual_index as m
import technical_tables as t

class TechnicalTableTests(unittest.TestCase):
    def test_error_table_and_exact_code(self):
        body="Error code    Description    Cause    Remedy\nE-013    Encoder error    Cable disconnected    Check connection\nE-13    Motor error    Unknown    Inspect motor"
        rows=t.extract_rows(body,"errors",["E013"])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["fields"]["error"],"E-013")
        self.assertEqual(rows[0]["fields"]["action"],"Check connection")
        self.assertEqual(rows[0]["verification"],"unverified")
        self.assertEqual(t.extract_rows("E-013    Encoder error","errors",["E013"]),[])
        self.assertEqual(t.extract_rows(body,"parameters",["E013"]),[])
    def test_parameter_table_no_inference(self):
        body="No.    Function    Setting range    Default value    Unit\n1    Maximum speed    100-7000    5500    rpm\n2    Start speed    100-5000    3500    rpm"
        rows=t.extract_rows(body,"parameters",["speed"])
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]["fields"]["default"],"5500")
        self.assertEqual(rows[0]["fields"]["range"],"100-7000")
        self.assertNotIn("minimum",rows[0]["fields"])
        self.assertEqual(len(t.extract_rows(body,"parameters",["1"])),1)
        self.assertEqual(t.extract_rows("No.    Function    Default value\n1    Speed", "parameters",["speed"]),[])
    def test_search_and_fallback(self):
        c=sqlite3.connect(":memory:")
        c.row_factory=sqlite3.Row
        c.executescript(m.SCHEMA)
        for id,brand,body in [("a","JACK","Error code    Description\nE-013    Encoder error"),("b","JACK","E-013 mentioned in prose"),("c","JUKI","Error code    Description\nE-013    Encoder error")]:
            c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(id,id+".pdf",brand,"TEST","Test",10,"1","2","3","hash",1,0,"test"))
            c.execute("INSERT INTO page_fts VALUES(?,?,?,?,?)",(id,1,body,m.codes(body),"text"))
        result=t.search(c,"E013","JACK",mode="errors")
        self.assertEqual(result["structured_rows"],1)
        self.assertEqual({r["id"] for r in result["results"]},{"a","b"})
        self.assertEqual(next(r for r in result["results"] if r["id"]=="b")["technical_rows"],[])
        c.close()
