import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import document_pipeline_admin as admin

class RecoveryCenterTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        (self.root/"requests").mkdir()
        patcher=patch.object(admin,"CONTROL",self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.rows=[]
        for n in range(1,26):
            self.rows.append(self.row(n))
        self.rows.extend([self.row(26,candidate=True,candidate_equivalent=True,publish_path="HOHSING/model/26.pdf"),self.row(27,status="PERMISSION"),self.row(28,status="QUARANTINED"),self.row(29,status="IMPORTED"),self.row(30,origin="download"),self.row(31,status="RETRY_BULK"),self.row(32,brand="TYPICAL"),self.row(33,backup=False)])
        self.save()
    def row(self,n,brand="HOHSING",**kw):
        return {"id":f"{n:064x}","path":f"{brand}/model/{n}.pdf","status":"REVIEW","origin":"bulk","backup":True,**kw}
    def save(self):
        (self.root/"status.json").write_text(json.dumps({"schema":1,"rows":self.rows,"counts":{"TEST":len(self.rows)},"sources":[]}))
    def call(self,view="audit",**kw):
        return admin.handle({"action":"recovery_list","view":view,**kw})
    def batch(self,operation,ids,confirmed=True):
        return admin.handle({"action":"recovery_batch","operation":operation,"ids":ids,"confirmed":confirmed})
    def test_filtered_counts_and_pagination(self):
        a=self.call(brand="HOHSING")
        self.assertEqual(a["counts"]["audit"],25)
        self.assertEqual(a["counts"]["approve"],1)
        self.assertEqual(a["counts"]["permission"],1)
        self.assertEqual(a["counts"]["pending"],1)
        self.assertEqual(len(a["rows"]),20)
        self.assertEqual(self.call(brand="HOHSING",offset=20)["total"],25)
        self.assertEqual(len(self.call(brand="HOHSING",offset=20)["rows"]),5)
        self.assertEqual(self.call(brand="HOHSING",offset=2000)["offset"],20)
        self.assertEqual(self.call(brand="TYPICAL",q="32.pdf")["total"],1)
        self.assertEqual(self.call("approve",brand="HOHSING")["rows"][0]["id"],self.rows[25]["id"])
    def test_batch_audit_only_eligible_and_pending(self):
        ids=[self.rows[i]["id"] for i in (0,1,25,26,27,28,29,30,32)]
        r=self.batch("retry",ids)
        self.assertEqual(r["queued"],ids[:2])
        self.assertEqual(len(r["rejected"]),7)
        for ident in ids[:2]:
            self.assertEqual(json.loads((self.root/"requests"/(ident+".json")).read_text()),{"id":ident,"action":"retry"})
        self.assertEqual(self.batch("retry",ids[:2])["queued"],[])
        self.assertEqual(self.call("pending",brand="HOHSING")["total"],3)
    def test_approval_requires_equivalence_and_explicit_confirmation(self):
        ident=self.rows[25]["id"]
        for operation,ids,confirmed in (("publish_candidate",[ident],False),("restore",[ident],True),("retry",["../x"],True),("retry",[ident,ident],True),("retry",[f"{n:064x}" for n in range(21)],True)):
            with self.assertRaises(ValueError):self.batch(operation,ids,confirmed)
        result=self.batch("publish_candidate",[self.rows[0]["id"],ident,self.rows[26]["id"]])
        self.assertEqual(result["queued"],[ident])
        self.assertEqual(len(result["rejected"]),2)
        self.assertEqual(json.loads((self.root/"requests"/(ident+".json")).read_text())["action"],"publish_candidate")
    def test_queue_cap_and_legacy_list(self):
        for n in range(100,200):(self.root/"requests"/(f"{n:064x}"+".json")).write_text("{}")
        result=self.batch("retry",[self.rows[0]["id"]])
        self.assertEqual(result["queued"],[])
        self.assertEqual(result["rejected"][0]["reason"],"Recovery queue full")
        self.assertEqual(len(admin.handle({"action":"list","offset":0})["rows"]),30)
        with self.assertRaises(ValueError):self.call(view="unknown")
