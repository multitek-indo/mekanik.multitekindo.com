import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from contextlib import closing
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import admin_server as a
import manual_index as m
import bulk_index as b

class AdminTests(unittest.TestCase):
    def test_snapshot_copy_and_totals(self):
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/"src.sqlite"
            target=Path(d)/"copy.sqlite"
            with closing(sqlite3.connect(source)) as c:
                c.executescript(m.SCHEMA)
                c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",("a","a.pdf","JACK","TEST","Test",1,"1","1","1","hash",3,1,"test"))
                c.commit()
            a.copy_snapshot(source,target)
            self.assertEqual(a.db_status(target)["pages"],3)
            self.assertEqual(target.stat().st_mode & 0o777,0o600)
            self.assertTrue(source.exists())
    def test_publication_checks_and_backup(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"manuals";root.mkdir()
            data=Path(d)/"data";data.mkdir()
            for name in ("database","backup","logs","inventory"):
                (data/name).mkdir()
            live=data/"database/manuals.sqlite"
            stage=data/"database/full-ocr-stage.sqlite"
            work=stage.with_name(stage.name+".work.sqlite")
            manifest=data/"inventory/full-approved.json"
            report=data/"logs/full-index.json"
            pdf=root/"a.pdf";pdf.write_bytes(b"%PDF-1.4\nfixture")
            sha=m.digest(pdf);sig=m.signature(pdf.stat());docid=hashlib.sha256(b"a.pdf").hexdigest()
            manifest.write_text(json.dumps({"schema":1,"documents":[{"path":"a.pdf","sha256":sha,"approved":True}]}))
            with closing(sqlite3.connect(stage)) as c:
                c.executescript(m.SCHEMA+b.EXTRA)
                c.executemany("INSERT INTO bulk_meta VALUES(?,?)",[("manifest_sha256",hashlib.sha256(manifest.read_bytes()).hexdigest()),("root",str(root))])
                c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(docid,"a.pdf","JACK","TEST","Test",*sig,sha,1,0,"test"))
                c.execute("INSERT INTO bulk_done VALUES(?,?,?,?,?,?)",("a.pdf",*sig,"indexed"))
                c.commit()
            a.copy_snapshot(stage,live)
            report.write_text(json.dumps({"ready":True,"failures":[],"completed":1,"approved":1,"documents":1,"pages":1,"missing_or_partial_pages":0}))
            with patch.multiple(a,DATA=data,LIVE=live,STAGE=stage,WORK=work,MANIFEST=manifest,REPORT=report),patch.object(a,"storage_guard"),patch.dict(os.environ,{"MTK_MANUAL_ROOT":str(root)}):
                work.touch()
                with self.assertRaisesRegex(ValueError,"not finished"):
                    a.validate_stage()
                work.unlink()
                self.assertEqual(a.validate_stage()["documents"],1)
                result=a.perform("publish")
                self.assertTrue((data/"backup"/result["backup"]).is_file())
                self.assertEqual(a.db_status(live)["documents"],1)
                pdf.write_bytes(b"%PDF-1.4\nchanged")
                with self.assertRaisesRegex(ValueError,"changed"):
                    a.validate_stage()
