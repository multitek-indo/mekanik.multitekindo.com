from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import business_leads as l

class LeadTests(unittest.TestCase):
    def test_manual_crud_and_stale_version(self):
        with tempfile.TemporaryDirectory() as d:
            file=Path(d)/"leads.sqlite"
            self.assertEqual(l.handle(file,"list",{"status":"","offset":0})["total"],0)
            fields={"company":"Workshop A","machine":"JACK 1790G","need":"Repair","note":"","kind":"repair","source":"reader","status":"new","followup":"2026-12-15"}
            self.assertTrue(l.handle(file,"save",{"id":"","updated":"","fields":fields})["saved"])
            row=l.handle(file,"list",{"status":"new","offset":0})["rows"][0]
            self.assertTrue(l.handle(file,"save",{"id":row["id"],"updated":row["updated"],"fields":{**fields,"status":"quotation"}})["saved"])
            with self.assertRaises(ValueError):
                l.handle(file,"save",{"id":row["id"],"updated":row["updated"],"fields":fields})
            row=l.handle(file,"list",{"status":"quotation","offset":0})["rows"][0]
            with self.assertRaises(ValueError):
                l.handle(file,"delete",{"id":row["id"],"updated":row["updated"],"confirmed":False})
            self.assertTrue(l.handle(file,"delete",{"id":row["id"],"updated":row["updated"],"confirmed":True})["deleted"])
            self.assertEqual(l.handle(file,"list",{"status":"","offset":0})["total"],0)
    def test_reject_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            file=Path(d)/"leads.sqlite"
            with self.assertRaises(ValueError):
                l.handle(file,"save",{"id":"","updated":"","fields":{}})
            self.assertFalse(file.exists())
