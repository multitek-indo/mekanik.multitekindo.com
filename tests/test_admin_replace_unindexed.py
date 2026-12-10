import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import admin_replace_unindexed as r
import manual_index as m
import bulk_index as bulk
import incremental as inc

class UnindexedReplacementTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.root=self.base/"manuals";self.root.mkdir()
        self.source=self.base/"recovery";self.source.mkdir()
        self.data=self.base/"data"
        self.inv=self.data/"inventory";self.inv.mkdir(parents=True)
        self.db=self.data/"database";self.db.mkdir()
        self.vault=self.base/"vault";self.vault.mkdir(mode=0o700)
        self.rel="JACK/A4/Instruction/a.pdf";self.srel="A4/Instruction/a.pdf"
        self.old=self.root/self.rel;self.old.parent.mkdir(parents=True)
        self.new=self.source/self.srel;self.new.parent.mkdir(parents=True)
        self.old_bytes=b"%PDF-1.4 broken"
        self.new_bytes=b"%PDF-1.4 recovered %%EOF"
        self.old.write_bytes(self.old_bytes);self.new.write_bytes(self.new_bytes)
        self.old.chmod(0o640)
        self.manifest=self.inv/"full-approved.json"
        self.manifest.write_text(json.dumps({"schema":1,"documents":[]}))
        self.job=self.db/"incremental-job.json";self.job.write_text('{"status":"published"}')
        for name in ("manuals.sqlite","full-ocr-stage.sqlite"):
            with closing(sqlite3.connect(self.db/name)) as c:
                c.executescript(m.SCHEMA+bulk.EXTRA+inc.LEDGER);c.commit()
        for name in (".incremental.lock",".bulk-index.lock"):(self.db/name).touch()
        self.add_patch(patch.multiple(r,ROOT=self.root,DATA=self.data,VAULT=self.vault,SOURCES={"JACK":(self.source,"JACK")}))
        self.add_patch(patch.object(r,"safe_private"))
        self.add_patch(patch.object(r.os,"fchown"))
        self.add_patch(patch.object(r.os,"listxattr",return_value=[]))
        self.add_patch(patch.object(r.pwd,"getpwnam",return_value=type("User",(),{"pw_gid":os.getgid()})()))
        self.add_patch(patch.object(r.shutil,"disk_usage",return_value=type("Disk",(),{"free":10*1024**3})()))
        self.report=self.inv/"replacement-audit-jack.json"
        self.refresh_report()

    def add_patch(self,p):
        p.start();self.addCleanup(p.stop)

    def refresh_report(self):
        def item(p,state,reason,pages):
            return {"state":state,"reason":reason,"pages":pages,"sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"signature":list(m.signature(p.stat()))}
        self.row={"path":self.rel,"source":self.srel,"decision":"unindexed_replacement_review","index":None,
                  "ledger_status":None,"same_model_duplicate":False,
                  "original":item(self.old,"invalid_structure","missing_eof",None),
                  "recovery":item(self.new,"valid","basic_checks_passed",2)}
        self.save_report()

    def save_report(self):
        raw=json.dumps({"schema":1,"brand":"JACK","mode":"read_only","scope":"exact_path_recovery_conflicts","index_changed":False,"rows":[self.row]}).encode()
        self.report.write_bytes(raw);self.sha=hashlib.sha256(raw).hexdigest()

    def apply(self,preview=False):
        return r.apply("JACK",self.rel,self.sha,"REPLACE",preview=preview)

    def test_preview_apply_and_rollback_preserve_index_and_original_bytes(self):
        before={p:p.read_bytes() for p in (self.db/"manuals.sqlite",self.db/"full-ocr-stage.sqlite",self.manifest,self.job)}
        self.assertEqual(self.apply(True)["status"],"eligible")
        self.assertEqual(list(self.vault.iterdir()),[])
        result=self.apply();tx=result["transaction"]
        self.assertEqual(self.old.read_bytes(),self.new_bytes)
        self.assertEqual((self.vault/tx/"original.bin").read_bytes(),self.old_bytes)
        self.assertEqual(r.read_journal(self.vault/tx)["state"],"replaced")
        self.assertEqual(r.rollback(tx,"ROLLBACK")["status"],"rolled_back")
        self.assertEqual(self.old.read_bytes(),self.old_bytes)
        self.assertEqual(self.old.stat().st_mode&0o777,0o640)
        self.assertEqual(r.rollback(tx,"ROLLBACK")["status"],"rolled_back")
        self.assertEqual({p:p.read_bytes() for p in before},before)

    def test_busy_stage_and_lock_reject(self):
        for status in ("queued","building","ready","publish_requested","failed"):
            self.job.write_text(json.dumps({"status":status}))
            with self.assertRaises(ValueError):self.apply()
        self.job.write_text('{"status":"published"}')
        stage=self.db/"incremental-stage.sqlite";stage.touch()
        with self.assertRaises(ValueError):self.apply()
        stage.unlink()
        with r.lock(".incremental.lock"):
            with self.assertRaises(BlockingIOError):self.apply()
        self.assertEqual(self.old.read_bytes(),self.old_bytes)

    def test_manifest_and_ledger_reserved_reject(self):
        self.manifest.write_text(json.dumps({"schema":1,"documents":[{"path":self.rel,"approved":False}]}))
        with self.assertRaisesRegex(ValueError,"manifest"):self.apply()
        self.manifest.write_text('{"schema":1,"documents":[]}')
        with closing(sqlite3.connect(self.db/"manuals.sqlite")) as c:
            c.execute("INSERT INTO incremental_done VALUES(?,?,?,?,?,?,?,?)",(self.rel,"a"*64,*m.signature(self.old.stat()),"duplicate","x"));c.commit()
        with self.assertRaisesRegex(ValueError,"processed"):self.apply()
        self.assertEqual(self.old.read_bytes(),self.old_bytes)

    def test_stale_file_hash_and_false_review_reject(self):
        self.new.write_bytes(b"%PDF-1.4 changed %%EOF")
        with self.assertRaisesRegex(ValueError,"stale"):self.apply()
        self.new.write_bytes(self.new_bytes);self.refresh_report()
        self.row["decision"]="different_valid_pdf";self.save_report()
        with self.assertRaises(ValueError):self.apply()
        self.assertEqual(list(self.vault.iterdir()),[])

    def test_crash_after_rename_can_roll_back_prepared_transaction(self):
        real=r.write_journal
        def interrupted(folder,obj):
            if obj["state"]=="replaced":raise OSError("simulated crash after rename")
            return real(folder,obj)
        with patch.object(r,"write_journal",side_effect=interrupted):
            with self.assertRaises(OSError):self.apply()
        tx=next(self.vault.iterdir()).name
        self.assertEqual(r.read_journal(self.vault/tx)["state"],"prepared")
        self.assertEqual(self.old.read_bytes(),self.new_bytes)
        self.assertEqual(r.rollback(tx,"ROLLBACK")["status"],"rolled_back")
        self.assertEqual(self.old.read_bytes(),self.old_bytes)

    def test_rollback_refuses_altered_or_indexed_target(self):
        tx=self.apply()["transaction"]
        self.old.write_bytes(b"unexpected modification")
        with self.assertRaisesRegex(ValueError,"changed"):r.rollback(tx,"ROLLBACK")
        self.old.write_bytes(self.new_bytes)
        self.manifest.write_text(json.dumps({"schema":1,"documents":[{"path":self.rel}]}))
        with self.assertRaisesRegex(ValueError,"manifest"):r.rollback(tx,"ROLLBACK")
        self.assertEqual(self.old.read_bytes(),self.new_bytes)

    def test_vault_limits_and_hardlinks_reject(self):
        with patch.object(r,"MAX_VAULT",1):
            with self.assertRaisesRegex(ValueError,"capacity"):self.apply()
        os.link(self.old,self.old.with_name("linked.pdf"))
        with self.assertRaisesRegex(ValueError,"hard links"):self.apply()
        self.assertEqual(list(self.vault.iterdir()),[])
