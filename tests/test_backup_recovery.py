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
import backup_recovery as r
import admin_server as a
import incremental as inc
import manual_index as m
import bulk_index as bulk
import restricted_access as access
import config_recovery as cfg

class BackupRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.data=self.base/"data"
        self.root=self.base/"manuals"
        for p in (self.root,self.data/"database",self.data/"backup"):
            p.mkdir(parents=True)
        self.live=self.data/"database/manuals.sqlite"
        self.folder=self.data/"backup"
        self.work=self.live.parent/"full-ocr-stage.sqlite.work.sqlite"
        self.old=self.root/"old.pdf"
        self.new=self.root/"new.pdf"
        self.old.write_bytes(b"%PDF-1.4 old")
        self.new.write_bytes(b"%PDF-1.4 new")
        self.approved=[{"path":"old.pdf","sha256":m.digest(self.old)}]
        self.fingerprint="a"*64
        self.source=self.folder/"manuals-20261210-180000-000001.sqlite"
        self.build(self.source,False)
        self.build(self.live,True)
        access.save(self.live.with_name("document-access.json"),{**access.EMPTY,"enabled":True,"keywords":["internal"]})
        self.patch=patch.multiple(a,DATA=self.data,LIVE=self.live,WORK=self.work)
        self.patch.start();self.addCleanup(self.patch.stop)
        for p in (patch.object(a,"storage_guard"),patch.object(a,"manifest_info",return_value=(self.approved,self.fingerprint)),
                  patch.dict(os.environ,{"MTK_MANUAL_ROOT":str(self.root)}),
                  patch.object(a.shutil,"disk_usage",return_value=type("Disk",(),{"free":20*1024**3})())):
            p.start();self.addCleanup(p.stop)
        inc.write({"status":"published","batch":"old-job"})

    def build(self,path,extra):
        with closing(sqlite3.connect(path)) as c:
            c.executescript(m.SCHEMA+bulk.EXTRA+inc.LEDGER)
            c.executemany("INSERT INTO bulk_meta VALUES(?,?)",[("format","bulk-v1"),("manifest_sha256",self.fingerprint),("root",str(self.root))])
            for p in ([self.old,self.new] if extra else [self.old]):
                sha=m.digest(p);sig=m.signature(p.stat())
                c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(sha,p.name,"QA","A4",p.stem,*sig,sha,1,0,"qa"))
                c.execute("INSERT INTO page_fts VALUES(?,?,?,?,?)",(sha,1,"test","","text"))
                if p==self.old:c.execute("INSERT INTO bulk_done VALUES(?,?,?,?,?,?)",(p.name,*sig,"indexed"))
                else:c.execute("INSERT INTO incremental_done VALUES(?,?,?,?,?,?,?,?)",(p.name,sha,*sig,"indexed","old-job"))
            c.commit()

    def request(self):
        return a.perform_restore({"confirm":"RESTORE","backup":self.source.name})

    def test_restore_keeps_policy_pdfs_and_creates_safety_backup(self):
        policy=self.live.with_name("document-access.json").read_bytes()
        result=self.request()
        self.assertEqual(result["documents"],1)
        self.assertEqual(a.db_status(self.live)["documents"],1)
        self.assertEqual(a.db_status(self.folder/result["safety_backup"])["documents"],2)
        self.assertEqual(self.live.with_name("document-access.json").read_bytes(),policy)
        self.assertTrue(self.new.is_file())
        self.assertEqual(inc.state()["status"],"idle")

    def test_active_batch_or_lock_prevents_restore(self):
        for state in ("queued","building","ready","publish_requested"):
            inc.write({"status":state})
            with self.assertRaises(ValueError):self.request()
        inc.write({"status":"published"})
        with inc.lock(self.live.parent/".incremental.lock"):
            with self.assertRaises(ValueError):self.request()
        self.assertEqual(a.db_status(self.live)["documents"],2)

    def test_changed_source_or_invalid_backup_rejected(self):
        self.old.write_bytes(b"changed source")
        with self.assertRaises(ValueError):self.request()
        self.assertEqual(a.db_status(self.live)["documents"],2)
        for name in ("../manuals.sqlite","/etc/passwd","daily:../../bad","random.sqlite"):
            with self.assertRaises(ValueError):r.select(self.folder,name)
        link=self.folder/"manuals-20261210-180000-000002.sqlite"
        link.symlink_to(self.source)
        with self.assertRaises(ValueError):r.select(self.folder,link.name)

    def test_retention_preserves_selected_temporarily_and_ignores_unrelated_files(self):
        for i in range(2,9):
            (self.folder/f"manuals-20261210-180000-{i:06d}.sqlite").write_bytes(b"x")
        unrelated=self.folder/"keep.sqlite";unrelated.write_bytes(b"keep")
        r.prune(self.folder,(self.source.name,))
        self.assertEqual(len(r.manual_files(self.folder)),5)
        self.assertTrue(self.source.is_file())
        r.prune(self.folder)
        self.assertEqual(len(r.manual_files(self.folder)),5)
        self.assertTrue(unrelated.is_file())

    def test_daily_selection_and_guard(self):
        day=self.folder/"scheduled/2026-12-10";day.mkdir(parents=True)
        (day/"manifest.json").write_text("{}")
        a.copy_snapshot(self.source,day/"manuals.sqlite")
        self.assertEqual(r.select(self.folder,"daily:2026-12-10"),day/"manuals.sqlite")
        self.assertEqual(r.listing(self.folder)["daily_count"],1)
        (day/"manuals.sqlite-wal").touch()
        with self.assertRaises(ValueError):r.select(self.folder,"daily:2026-12-10")

    def test_historical_keywords_read_as_draft_only(self):
        day=self.folder/"scheduled/2026-12-10";day.mkdir(parents=True)
        (day/"manifest.json").write_text("{}")
        a.copy_snapshot(self.source,day/"manuals.sqlite")
        access.save(day/"document-access.json",{**access.EMPTY,"enabled":True,"keywords":["old rule"]})
        before=self.live.with_name("document-access.json").read_bytes()
        self.assertEqual(r.saved_keywords(self.folder,"daily:2026-12-10"),{"keywords":["old rule"],"enabled":True})
        self.assertEqual(self.live.with_name("document-access.json").read_bytes(),before)
        (day/"document-access.json").unlink()
        (day/"document-access.json").symlink_to(self.live.with_name("document-access.json"))
        with self.assertRaises(ValueError):r.saved_keywords(self.folder,"daily:2026-12-10")

class ConfigRecoveryTests(unittest.TestCase):
    def test_only_fixed_configuration_keys(self):
        self.assertEqual(cfg.resolve_key("hub-env"),Path("/etc/multitek-mechanic-hub.env"))
        self.assertEqual(cfg.resolve_key("hub.service.d/90-prerender.conf"),Path("/etc/systemd/system/multitek-mechanic-hub.service.d/90-prerender.conf"))
        for key in ("../../etc/shadow","hub.service.d/../../passwd","ssh.service","cloudflared.service"):
            with self.assertRaises(ValueError):cfg.resolve_key(key)

    def test_fixture_backup_and_single_file_restore_without_root(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);store=base/"backup";store.mkdir(mode=0o700)
            config=base/"fixture.env";config.write_bytes(b"old settings")
            def fixture_read(p):
                return p.read_bytes(),{"mode":0o600,"gid":os.getgid()}
            with patch.multiple(cfg,BASE=store,FILES={"hub-env":config}),patch.object(cfg,"inventory",return_value={"hub-env":config}),patch.object(cfg,"safe_dir"),patch.object(cfg,"read_config",side_effect=fixture_read),patch.object(cfg.os,"fchown"):
                stamp=cfg.backup()
                config.write_bytes(b"new settings")
                with self.assertRaises(ValueError):cfg.restore(stamp,"hub-env","NO")
                safety=cfg.restore(stamp,"hub-env","RESTORE")
                self.assertEqual(config.read_bytes(),b"old settings")
                e=cfg.load_manifest(store/safety)["files"]["hub-env"]
                self.assertEqual((store/safety/e["blob"]).read_bytes(),b"new settings")
                e=cfg.load_manifest(store/stamp)["files"]["hub-env"]
                (store/stamp/e["blob"]).write_bytes(b"corrupt")
                with self.assertRaises(ValueError):cfg.restore(stamp,"hub-env","RESTORE")
