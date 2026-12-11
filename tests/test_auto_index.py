import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import auto_index as auto
import incremental as inc
import manual_index as m

class AutoIndexTests(unittest.TestCase):
    def test_preflight(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            f=root/"manual.pdf"
            f.write_bytes(b"%PDF-1.7 test")
            row={"path":f.name,"sha256":m.digest(f),"signature":list(m.signature(f.stat()))}
            def result(info,rc=0):
                return SimpleNamespace(returncode=rc,stdout=info,stderr="trailer error")
            for info,rc,expected in [
                ("Pages: 1\nEncrypted: no\n",0,None),
                ("Pages: 1\nEncrypted: yes (print:yes copy:no)\n",0,"HOLD"),
                ("Pages: 1\nEncrypted: yes (print:yes copy:yes)\n",0,None),
                ("Pages: 0\nEncrypted: no\n",0,"Invalid page count"),
                ("",1,"pdfinfo failed"),
                ("Pages: 1\n",0,"encryption status unknown"),
            ]:
                with self.subTest(info=info,rc=rc),patch.object(auto.subprocess,"run",return_value=result(info,rc)):
                    reason=auto.preflight(root,row)
                    if expected is None:
                        self.assertIsNone(reason)
                    else:
                        self.assertIn(expected,reason)
            f.write_bytes(b"%PDF-1.7 changed")
            self.assertIn("Source changed",auto.preflight(root,row))

    def test_worker_marks_document_failure(self):
        state={}
        with patch.object(m,"extract",side_effect=ValueError("broken PDF")):
            with self.assertRaises(ValueError):
                list(inc.document_pages(state,{"path":"brand/broken.pdf"},Path("broken.pdf")))
        self.assertEqual(state["failed_document"],"brand/broken.pdf")

    def test_worker_does_not_mark_unexpected_infrastructure_error(self):
        state={}
        with patch.object(m,"extract",side_effect=FileNotFoundError("pdfinfo unavailable")):
            with self.assertRaises(FileNotFoundError):
                list(inc.document_pages(state,{"path":"brand/file.pdf"},Path("file.pdf")))
        self.assertNotIn("failed_document",state)

    def test_stability_and_bad_pdf_isolation(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            rows=[]
            for name in ("bad.pdf","good.pdf"):
                f=root/name
                f.write_bytes(b"%PDF-1.7 test")
                os.utime(f,(100,100))
                rows.append({"path":name,"sha256":m.digest(f),"signature":list(m.signature(f.stat()))})
            with patch.object(inc.a,"LIVE",root/"manuals.sqlite"),patch.object(inc.a,"storage_guard"),patch.object(inc,"state",return_value={"status":"idle"}),patch.object(auto.workflow,"pending_candidates",return_value=rows),patch.object(auto.workflow,"settings",return_value={"can_publish":True}),patch.dict(os.environ,{"MTK_MANUAL_ROOT":str(root)}),patch.object(auto,"preflight",side_effect=lambda root,row:"pdfinfo failed" if row["path"]=="bad.pdf" else None),patch.object(inc,"approve",return_value={"batch":"test"}) as approve,patch.object(auto.time,"time",return_value=1000) as clock:
                auto.tick()
                approve.assert_not_called()
                clock.return_value=1121
                auto.tick()
                approve.assert_called_once_with({"documents":[{"path":"good.pdf","sha256":rows[1]["sha256"]}],"confirmed":True})
                import json
                saved=json.loads((root/"auto-index-state.json").read_text())
                self.assertIn("bad.pdf",saved["rejected"])

    def test_ready_uses_saved_policy(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            with patch.object(inc.a,"LIVE",root/"manuals.sqlite"),patch.object(inc.a,"storage_guard"),patch.object(inc,"state",return_value={"status":"ready","batch":"qa","documents":[]}),patch.dict(os.environ,{"MTK_MANUAL_ROOT":str(root)}),patch.object(auto.workflow,"settings",return_value={"can_publish":True,"token":"saved"}),patch.object(auto.workflow,"publish_saved") as publish:
                auto.tick()
                publish.assert_called_once_with({"batch":"qa","confirmed":True,"policy_token":"saved","use_saved_policy":True})

if __name__=="__main__":
    unittest.main()
