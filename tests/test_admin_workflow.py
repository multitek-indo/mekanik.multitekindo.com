import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import admin_workflow as w
import incremental as inc
import admin_server as admin
import manual_index as m
import restricted_access as access

class AdminWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.live=self.base/"manuals.sqlite"
        self.stage=self.base/"incremental-stage.sqlite"
        self.policy_path=self.base/"document-access.json"
        self.batch="qa-batch"
        self.old="a"*64
        self.new="b"*64
        self.manual="c"*64
        with closing(sqlite3.connect(self.live)) as c:
            c.executescript(m.SCHEMA)
            self.row(c,self.old,"old.pdf","Old","previous","old OCR",0)
            c.commit()
        with closing(sqlite3.connect(self.stage)) as c:
            c.executescript(m.SCHEMA+inc.LEDGER)
            self.row(c,self.old,"old.pdf","Old","previous","old OCR",0)
            self.row(c,self.new,"new.pdf","New","contains U17","new OCR",1)
            self.row(c,self.manual,"manual.pdf","Manual","public words","new OCR",0)
            for ident,rel in ((self.new,"new.pdf"),(self.manual,"manual.pdf")):
                c.execute("INSERT INTO incremental_done VALUES(?,?,?,?,?,?,?,?)",(rel,ident,1,"1","1","1","indexed",self.batch))
            c.commit()
        self.patch=patch.object(admin,"LIVE",self.live)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.job={"batch":self.batch,"status":"ready","documents":[],
                  "stage_signature":list(m.signature(self.stage.stat())),
                  "base_signature":list(m.signature(self.live.stat()))}
        inc.write(self.job)

    def row(self,c,ident,rel,title,body,config,missing):
        c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(ident,rel,"JACK","A4",title,1,"1","1","1",ident,1,missing,config))
        c.execute("INSERT INTO page_fts VALUES(?,?,?,?,?)",(ident,1,body,"","text"))

    def save_policy(self):
        policy={**access.EMPTY,"enabled":True,"keywords":["u17"],"lock_incomplete":False,
                "checked":{self.old+":"+self.old:["JACK","A4","Old",1,0,"previous OCR"]},
                "matches":[self.old],"manual":[self.manual],"covers":[self.manual],"verified_incomplete":[]}
        access.save(self.policy_path,policy)
        return policy

    def payload(self,**extra):
        return {"batch":self.batch,"confirmed":True,"use_saved_policy":True,
                "policy_token":w.settings(self.live)["token"],**extra}

    def test_saved_rules_preserved_and_only_queue(self):
        before=self.save_policy()
        live_hash=hashlib.sha256(self.live.read_bytes()).hexdigest()
        stage_hash=hashlib.sha256(self.stage.read_bytes()).hexdigest()
        info=w.settings(self.live)
        self.assertEqual(info["keywords"],["u17"])
        self.assertTrue(info["enabled"])
        self.assertFalse(info["lock_incomplete"])
        self.assertEqual(w.publish_saved(self.payload())["status"],"publish_requested")
        after=access.load(self.policy_path,access.EMPTY)
        self.assertEqual(after["keywords"],before["keywords"])
        self.assertEqual(after["manual"],before["manual"])
        self.assertEqual(after["covers"],before["covers"])
        self.assertFalse(after["lock_incomplete"])
        self.assertIn(self.old,after["matches"])
        self.assertIn(self.new,after["matches"])
        self.assertIn(before["checked"][self.old+":"+self.old],after["checked"][self.old+":"+self.old])
        self.assertEqual(hashlib.sha256(self.live.read_bytes()).hexdigest(),live_hash)
        self.assertEqual(hashlib.sha256(self.stage.read_bytes()).hexdigest(),stage_hash)
        self.assertEqual(inc.state()["status"],"publish_requested")
        with closing(access.open_index(self.stage)) as c:
            for ident,reason in ((self.new,"Keyword"),(self.manual,"Manual")):
                row=c.execute("SELECT * FROM docs WHERE id=?",(ident,)).fetchone()
                self.assertIn(reason,access.reasons(after,row))
                self.assertTrue(access.is_checked(after,row))
        with self.assertRaises(ValueError):
            w.publish_saved(self.payload())

    def test_missing_policy_and_stale_or_unconfirmed_requests(self):
        self.assertFalse(w.settings(self.live)["can_publish"])
        with self.assertRaises(ValueError):
            w.publish_saved(self.payload())
        self.save_policy()
        for extra in ({"confirmed":False},{"batch":"stale"},{"policy_token":"stale"}):
            with self.assertRaises(ValueError):
                w.publish_saved(self.payload(**extra))
        self.assertEqual(inc.state()["status"],"ready")

    def test_stage_change_and_busy_worker_rejected(self):
        self.save_policy()
        with inc.lock(inc.paths()[2]):
            with self.assertRaises(ValueError):
                w.publish_saved(self.payload())
        with closing(sqlite3.connect(self.stage)) as c:
            c.execute("UPDATE docs SET title='changed' WHERE id=?",(self.new,))
            c.commit()
        with self.assertRaises(ValueError):
            w.publish_saved(self.payload())
        self.assertEqual(inc.state()["status"],"ready")

    def test_explicit_off_mode_unchanged(self):
        policy={**access.EMPTY,"enabled":False,"manual":[self.manual]}
        access.save(self.policy_path,policy)
        self.assertFalse(w.settings(self.live)["enabled"])
        self.assertTrue(w.settings(self.live)["can_publish"])
        raw=self.policy_path.read_bytes()
        self.assertEqual(w.publish_saved(self.payload())["status"],"publish_requested")
        self.assertEqual(self.policy_path.read_bytes(),raw)

    def test_stale_scan_hides_published_paths_and_processed_duplicates(self):
        with closing(sqlite3.connect(self.live)) as c:
            c.executescript(inc.LEDGER)
            c.execute("INSERT INTO incremental_done VALUES(?,?,?,?,?,?,?,?)",("duplicate.pdf",self.old,1,"1","1","1","duplicate","previous"))
            c.commit()
        rows=[{"path":rel} for rel in ("old.pdf","duplicate.pdf","new.pdf")]
        with patch.object(inc,"list_candidates",return_value=rows):
            self.assertEqual(w.pending_candidates(),[{"path":"new.pdf"}])
