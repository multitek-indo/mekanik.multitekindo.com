import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import maintenance as t
import manual_index as m

class MaintenanceTests(unittest.TestCase):
    def test_scan_without_approval_changes(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);root=base/"manuals";root.mkdir()
            old=root/"old.pdf";old.write_bytes(b"%PDF-1.4\nold")
            new=root/"new.pdf";new.write_bytes(b"%PDF-1.4\nnew")
            (root/"bad.pdf").write_bytes(b"bad")
            (root/"pending.pdf").write_bytes(b"%PDF-1.4\npending")
            sha=m.digest(old);manifest=base/"approved.json"
            manifest.write_text(json.dumps({"schema":1,"documents":[{"path":"old.pdf","sha256":sha,"approved":True},{"path":"pending.pdf","sha256":"a"*64,"approved":True},{"path":"missing.pdf","sha256":"b"*64,"approved":True}]}))
            raw=manifest.read_bytes();live=base/"manuals.sqlite"
            with closing(sqlite3.connect(live)) as c:
                c.executescript(m.SCHEMA)
                c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",("id","old.pdf","JACK","TEST","Test",*m.signature(old.stat()),sha,1,0,"test"))
                c.commit()
            old.write_bytes(b"%PDF-1.4\nchanged")
            out=base/"scan.json"
            result=t.scan(root,manifest,live,base/"stage",base/"work",out)
            self.assertEqual(result["counts"],{"new":1,"changed":1,"missing":1,"invalid":1})
            self.assertEqual(result["pending_baseline"],1)
            self.assertTrue(all(x["approved"] is False for x in json.loads(out.read_text())["documents"]))
            self.assertEqual(manifest.read_bytes(),raw)
    def test_backup_keeps_both_databases(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);live=base/"manuals.sqlite";review=base/"technical-reviews.sqlite"
            leads=base/"business-leads.sqlite"
            for p in (live,review,leads):
                with closing(sqlite3.connect(p)) as c:
                    c.execute("CREATE TABLE demo(v)")
                    c.execute("INSERT INTO demo VALUES(42)")
                    c.commit()
            with patch.object(t.shutil,"disk_usage",return_value=type("Disk",(),{"free":10*1024**3})()):
                result=t.backup(live,review,base/"scheduled",leads)
                self.assertEqual(result["status"],"created")
                dest=base/"scheduled"/result["date"]
                self.assertEqual(set(p.name for p in dest.iterdir()),{"manuals.sqlite","technical-reviews.sqlite","business-leads.sqlite","manifest.json"})
                self.assertEqual(t.backup(live,review,base/"scheduled")["status"],"already_exists")

    def test_incremental_ledger_prevents_reapproval(self):
        import incremental as i
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);root=base/"manuals";root.mkdir()
            old=root/"old.pdf";old.write_bytes(b"%PDF-1.4\nold")
            new=root/"new.pdf";new.write_bytes(b"%PDF-1.4\nnew")
            manifest=base/"approved.json"
            manifest.write_text(json.dumps({"schema":1,"documents":[{"path":"old.pdf","sha256":m.digest(old),"approved":True}]}))
            live=base/"manuals.sqlite"
            with closing(sqlite3.connect(live)) as c:
                c.executescript(m.SCHEMA)
                c.execute(i.LEDGER)
                c.execute("INSERT INTO incremental_done VALUES(?,?,?,?,?,?,?,?)",("new.pdf",m.digest(new),*m.signature(new.stat()),"duplicate","batch"))
                c.commit()
            result=t.scan(root,manifest,live,base/"stage",base/"work",base/"scan.json")
            self.assertEqual(result["counts"]["new"],0)
            self.assertEqual(result["pending_baseline"],1)
