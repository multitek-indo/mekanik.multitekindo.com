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

    def test_jack_real_layout_regressions(self):
        body=" E-011                    The spindle overload                    Turn off Machine\n E-012                          IPM flow                          Turn off Machine\n E-013                Encoder error or unconnected                Turn off Machine\n E-014                    Motor running error                     Turn off Machine"
        rows=t.extract_rows(body,"errors",["E013"])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["fields"]["description"],"Encoder error or unconnected")
        self.assertEqual(rows[0]["fields"]["unlabeled"],"Turn off Machine")
        self.assertNotIn("action",rows[0]["fields"])
        body="Parameter Description\nNumber\n    1  Maximum Speed        100 - 7000                5500\n     2   Needle Stop Position     0- 1                       0         0: Upper Position\n     3   Sewing Start Speed       100 - 7000          3500\n1000Q6 Fault Code Table\nE05     Speed Controller Signal Abnormality"
        rows=t.extract_rows(body,"parameters",["speed"],"1000Q6Electronic Control参数表-English")
        self.assertEqual([r["fields"]["parameter"] for r in rows],["1","3"])
        self.assertEqual(rows[0]["fields"]["range"],"100 - 7000")
        self.assertEqual(rows[0]["fields"]["unlabeled_value"],"5500")
        self.assertNotIn("default",rows[0]["fields"])
    def test_generic_fault_header(self):
        rows=t.extract_rows("Code    Fault Meaning    Solution\nE07     Motor Stalled    Check motor", "errors", ["E07"])
        self.assertEqual(rows[0]["fields"]["action"],"Check motor")
        self.assertEqual(t.extract_rows("Code    Fault Meaning    Solution\nP01     Other    Test", "errors", ["P01"]),[])

    def test_wrapped_error_description_and_no_shared_action(self):
        body=(" E-013       Encoder error or      1、   Check the connection of Main motor cables (X4 & X5 Port\n"
              "              unconnected               Cable on control box)\n"
              " E-014     Motor running error     2、   Make sure the mechanical part is not blocked\n"
              "                                   3、   Check the condition of main motor")
        rows=t.extract_rows(body,"errors",["E013"])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["fields"]["description"],"Encoder error or unconnected")
        self.assertNotIn("action",rows[0]["fields"])
        self.assertIn("Cable on control box)",rows[0]["source_row"])
        self.assertNotIn("E-014",rows[0]["source_row"])
    def test_wrapped_parameter_description(self):
        body=("Parameter Description\n"
              "40   Rear Presser Foot Lift 0 - 2000         120 Presser Foot Lift Speed After Thread Trimming\n"
              "     Start Time                                  Completed\n"
              "41   Presser Foot Full      10 - 990         100\n"
              "     Output Time")
        rows=t.extract_rows(body,"parameters",["speed"])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["fields"]["description"],"Rear Presser Foot Lift Start Time")
        self.assertNotIn("default",rows[0]["fields"])
