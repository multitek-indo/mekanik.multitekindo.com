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
import incremental as i
import admin_server as a
import manual_index as m

class IncrementalTests(unittest.TestCase):
    def test_approval_build_publish_and_duplicate(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"source";root.mkdir()
            data=Path(d)/"data";data.mkdir()
            for x in ("database","inventory","backup"):
                (data/x).mkdir()
            live=data/"database/manuals.sqlite"
            old=root/"old.pdf";old.write_bytes(b"%PDF-1.4\nold")
            new=root/"new.pdf";new.write_bytes(b"%PDF-1.4\nnew")
            dup=root/"dup.pdf";dup.write_bytes(new.read_bytes())
            with closing(sqlite3.connect(live)) as c:
                c.executescript(m.SCHEMA)
                c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",("old","old.pdf","Lainnya","","old",*m.signature(old.stat()),m.digest(old),1,0,"test"))
                c.commit()
            entries=[{"path":p.name,"sha256":m.digest(p),"signature":list(m.signature(p.stat())),"status":"new"} for p in (new,dup)]
            (data/"inventory/maintenance-scan.json").write_text(json.dumps({"documents":entries}))
            approval={"documents":[{"path":x["path"],"sha256":x["sha256"]} for x in entries],"confirmed":True}
            with patch.multiple(a,DATA=data,LIVE=live),patch.object(a,"storage_guard"),patch.object(i,"ready_base",return_value=[]),patch.dict(os.environ,{"MTK_MANUAL_ROOT":str(root)}),patch.object(i.shutil,"disk_usage",return_value=type("Disk",(),{"free":10*1024**3})()),patch.object(m,"extract",return_value=[(1,"sample","text")]) as extract:
                with self.assertRaises(ValueError):
                    i.approve({**approval,"confirmed":False})
                job=i.approve(approval)
                i.run()
                self.assertEqual(i.state()["status"],"ready")
                self.assertEqual(i.state()["added"],1)
                self.assertEqual(i.state()["duplicates"],1)
                self.assertEqual(extract.call_count,1)
                self.assertEqual(a.db_status(live)["documents"],1)
                with self.assertRaises(ValueError):
                    i.request("publish",{"batch":job["batch"],"confirmed":False})
                with self.assertRaisesRegex(ValueError,"Save document access policy"):
                    i.request("publish",{"batch":job["batch"],"confirmed":True})
                import restricted_access as access
                access.handle(live,data/"missing-stage",data/"missing-work","classify",{"keywords":["sample"],"confirmed":True})
                import admin_workflow as workflow
                def publish_saved():
                    return workflow.publish_saved({"batch":job["batch"],"confirmed":True,
                        "use_saved_policy":True,"policy_token":workflow.settings(live)["token"]})
                publish_saved()
                # Simulate an admin saving new keywords after classification.
                access.handle(live,data/"missing-stage",data/"missing-work","classify",
                              {"keywords":["sample","another"],"confirmed":True})
                i.run()
                self.assertEqual(i.state()["status"],"ready")
                self.assertEqual(a.db_status(live)["documents"],1)
                publish_saved()
                i.run()
                with closing(access.open_index(live)) as c:
                    row=c.execute("SELECT id,sha,brand,model,title,pages,missing,config FROM docs WHERE rel='new.pdf'").fetchone()
                    policy=access.load(live.with_name("document-access.json"),access.EMPTY)
                    self.assertIn("Keyword",access.reasons(policy,row))
                self.assertEqual(i.state()["status"],"published")
                self.assertEqual(a.db_status(live)["documents"],2)
                self.assertEqual(len(list((data/"backup").glob("manuals-*.sqlite"))),1)
                with self.assertRaises(ValueError):
                    i.approve(approval)
    def test_changed_source_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/"new.pdf";p.write_bytes(b"%PDF-1.4\nnew")
            row={"path":p.name,"sha256":m.digest(p),"signature":list(m.signature(p.stat()))}
            p.write_bytes(b"%PDF-1.4\nchanged")
            with self.assertRaises(ValueError):
                i.assert_source(root,row)
