import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import document_pipeline as p

class AutoArchiveAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        (self.root/"requests").mkdir()
        self.sha="a"*64
        rel="TEST/model/manual.pdf"
        self.key=p.ident(rel,self.sha)
        self.row={"path":rel,"sha":self.sha,"origin":"bulk","status":"REVIEW","backup":True,"attempts":0,"reason":"OTHER_QPDF_WARNING: fixture","updated":1}
        self.state={"records":{self.key:self.row}}
        for name,value in (("CONTROL",self.root),("STATE",self.state)):
            patcher=patch.object(p,name,value);patcher.start();self.addCleanup(patcher.stop)

    def test_opt_in_and_resource_guard(self):
        with patch.object(p.bulk.intel,"resource_budget",return_value=(2,"OCR")),patch.object(p,"audit_bulk_row") as audit:
            self.assertFalse(p.process_auto_archive({}))
            self.assertFalse(p.process_auto_archive({"auto_archive_audit":False}))
            self.assertFalse(p.process_auto_archive({"auto_archive_audit":True}))
            audit.assert_not_called()

    def test_eligible_oldest_only(self):
        other={**self.row,"path":"TEST/model/new.pdf","updated":2}
        key=p.ident(other["path"],other["sha"])
        self.state["records"][key]=other
        with patch.object(p.bulk.intel,"resource_budget",return_value=(8,"Normal")),patch.object(p,"audit_bulk_row",return_value=True) as audit:
            self.assertTrue(p.process_auto_archive({"auto_archive_audit":True}))
            audit.assert_called_once_with(self.key,self.row,automatic=True)

    def test_manual_priority(self):
        with patch.object(p.bulk.intel,"resource_budget",return_value=(8,"Normal")),patch.object(p,"audit_bulk_row") as audit:
            (self.root/"requests"/(self.key+".json")).write_text("{}")
            self.assertFalse(p.process_auto_archive({"auto_archive_audit":True}))
            (self.root/"requests"/(self.key+".json")).unlink()
            self.state["records"]["other"]={"status":"RETRY_BULK"}
            self.assertFalse(p.process_auto_archive({"auto_archive_audit":True}))
            audit.assert_not_called()

    def test_ineligible_never_auto_audited(self):
        self.assertTrue(p.auto_audit_eligible(self.key,self.row))
        for change in ({"reason":"PERMISSION: encrypted"},{"reason":"QPDF_FATAL: damaged"},{"reason":"PDFINFO_FAILED: bad"},{"reason":"Archived audit failed: x"},{"backup":False},{"origin":"download"},{"candidate":True},{"candidate_equivalent":True},{"attempts":1},{"auto_audit_state":"started"},{"auto_audit_state":"failed"},{"status":"IMPORTED"},{"sha":"b"*64}):
            with self.subTest(change=change):
                self.assertFalse(p.auto_audit_eligible(self.key,{**self.row,**change}))

    def test_missing_archive_marks_failed_once_no_publication(self):
        with patch.object(p,"VAULT",self.root),patch.object(p,"save"),patch.object(p,"scratch") as scratch,patch.object(p,"publish_new") as publish:
            self.assertTrue(p.audit_bulk_row(self.key,self.row,automatic=True))
            self.assertEqual(self.row["auto_audit_state"],"failed")
            self.assertEqual(self.row["status"],"REVIEW")
            self.assertEqual(self.row["attempts"],1)
            self.assertFalse(p.auto_audit_eligible(self.key,self.row))
            scratch.assert_not_called();publish.assert_not_called()

    def test_publication_request_refuses_unaudited_candidate(self):
        request=self.root/"requests"/(self.key+".json")
        request.write_text(__import__("json").dumps({"id":self.key,"action":"publish_candidate"}))
        with patch.object(p,"save"),patch.object(p,"publish_new") as publish,patch.object(p,"scratch") as scratch:
            self.assertTrue(p.request_one())
            self.assertIn("Equivalent bulk candidate not available",self.state["error"])
            self.assertEqual(self.row["status"],"REVIEW")
            self.assertFalse(request.exists())
            publish.assert_not_called()
            scratch.assert_not_called()

    def test_explicit_publication_request_for_equivalent_candidate(self):
        from contextlib import contextmanager
        import json
        self.row.update(candidate=True,candidate_equivalent=True,candidate_sha="c"*64,publish_path=self.row["path"],auto_audit_state="passed")
        request=self.root/"requests"/(self.key+".json")
        request.write_text(json.dumps({"id":self.key,"action":"publish_candidate"}))
        candidate=self.root/"verified.pdf"
        archive=self.root/"originals"/(self.key+".pdf")
        def checked_copy(path,expected):
            self.assertEqual(path,self.root/"candidates"/(self.key+".pdf"))
            self.assertEqual(expected,self.row["candidate_sha"])
            return candidate,expected
        @contextmanager
        def scratch():
            yield self.root,None,checked_copy
        from types import SimpleNamespace
        def digest(path):
            self.assertEqual(path,archive)
            return self.sha
        with patch.object(p,"VAULT",self.root),patch.object(p,"save"),patch.object(p,"bulk_candidate_path",return_value=self.row["path"]),patch.object(p,"scratch",scratch),patch.object(p.health,"digest",side_effect=digest),patch.object(p.health,"inspect",return_value=1),patch.object(p.health,"check",return_value=SimpleNamespace(returncode=0)),patch.object(p,"publish_new",return_value="IMPORTED") as publish:
            self.assertTrue(p.request_one())
            publish.assert_called_once_with(self.row["path"],candidate)
            self.assertEqual(self.row["status"],"IMPORTED")
            self.assertEqual(self.row["published_path"],self.row["path"])
            self.assertFalse(request.exists())
