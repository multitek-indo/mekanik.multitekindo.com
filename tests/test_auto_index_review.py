import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import auto_index as auto
import auto_index_review as review
import incremental as inc
import manual_index as m

class FailureReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.live=self.root/"manuals.sqlite"
        self.scan=self.root/"inventory/maintenance-scan.json"
        self.scan.parent.mkdir()
        self.file=self.root/"broken.pdf"
        self.file.write_bytes(b"%PDF-1.7 broken")
        self.row={"path":self.file.name,"status":"new","sha256":m.digest(self.file),
                  "signature":list(m.signature(self.file.stat()))}
        self.scan.write_text(json.dumps({"documents":[self.row]}))
        saved={"observed":{}}
        for t in (100,220,460):
            auto.record_failure(saved,self.row,"pdfinfo error","preflight",t)
        (self.root/"auto-index-state.json").write_text(json.dumps(saved))
        p=patch.multiple(inc.a,LIVE=self.live,DATA=self.root)
        p.start();self.addCleanup(p.stop)
        e=patch.dict(os.environ,{"MTK_MANUAL_ROOT":str(self.root),"MTK_AUTO_INDEX":"1"})
        e.start();self.addCleanup(e.stop)

    def test_list_and_removal_request_never_delete(self):
        result=review.handle({"action":"list","offset":0})
        self.assertEqual(result["total"],1)
        row=result["rows"][0]
        self.assertEqual(row["attempts"],3)
        self.assertTrue(review.summary()["enabled"])
        with self.assertRaises(ValueError):
            review.handle({"action":"request_removal","id":row["id"],"confirmed":False})
        review.handle({"action":"request_removal","id":row["id"],"confirmed":True})
        self.assertTrue(self.file.exists())
        self.assertEqual(review.handle({"action":"list"})["rows"][0]["decision"]["action"],"request_removal")

    def test_retry_and_preview_verify_current_source(self):
        row=review.handle({"action":"list"})["rows"][0]
        self.file.write_bytes(b"%PDF-1.7 replaced")
        with self.assertRaises(ValueError):
            review.handle({"action":"preview","id":row["id"],"page":1})
        with self.assertRaises(ValueError):
            review.handle({"action":"retry","id":row["id"],"confirmed":True})
        with self.assertRaises(ValueError):
            review.handle({"action":"preview","id":"../../etc/passwd","page":1})

    def test_preview_returns_only_png_and_retry_resets(self):
        from types import SimpleNamespace
        import base64
        row=review.handle({"action":"list"})["rows"][0]
        image=b"\x89PNG\r\n\x1a\nfixture"
        def render(args,**kwargs):
            Path(args[-1]+".png").write_bytes(image)
            return SimpleNamespace(returncode=0,stderr=b"")
        with patch.object(review.subprocess,"run",side_effect=render):
            data=review.handle({"action":"preview","id":row["id"],"page":1})
            self.assertEqual(set(data),{"page","image"})
            self.assertEqual(base64.b64decode(data["image"]),image)
        review.handle({"action":"retry","id":row["id"],"confirmed":True})
        self.assertEqual(review.handle({"action":"list"})["total"],0)
        self.assertTrue(self.file.exists())

    def test_original_is_exact_and_requires_current_fingerprint_and_confirmation(self):
        row=review.handle({"action":"list"})["rows"][0]
        request={"action":"original","id":row["id"],"confirmed":True}
        before=self.file.read_bytes()
        self.assertEqual(review.original(request),before)
        with self.assertRaises(ValueError):
            review.original({**request,"confirmed":False})
        with self.assertRaises(ValueError):
            review.original({**request,"path":"/etc/passwd"})
        with patch.object(review,"MAX_ORIGINAL",1):
            with self.assertRaises(ValueError):
                review.original(request)
        self.assertEqual(self.file.read_bytes(),before)
        self.file.write_bytes(b"%PDF-1.7 changed")
        with self.assertRaises(ValueError):
            review.original(request)

    def test_alternate_preview_and_failure_do_not_publish_or_modify_source(self):
        from types import SimpleNamespace
        row=review.handle({"action":"list"})["rows"][0]
        request={"action":"preview","id":row["id"],"page":1}
        before=self.file.read_bytes()
        def render(args,**kwargs):
            if args[0]=="pdftoppm":
                return SimpleNamespace(returncode=1,stderr=b"bad trailer")
            Path(args[args.index("-o")+1]).write_bytes(b"\x89PNG\r\n\x1a\nfixture")
            return SimpleNamespace(returncode=0,stderr=b"")
        with patch.object(review.shutil,"which",return_value="/usr/bin/mutool"),patch.object(review.subprocess,"run",side_effect=render):
            result=review.handle(request)
            self.assertIn("MuPDF",result["renderer"])
        with patch.object(review.shutil,"which",return_value=None),patch.object(review.subprocess,"run",return_value=SimpleNamespace(returncode=1,stderr=b"bad trailer")):
            with self.assertRaisesRegex(ValueError,"bad trailer"):
                review.handle(request)
        self.assertEqual(self.file.read_bytes(),before)
        self.assertEqual(review.handle({"action":"list"})["rows"][0]["status"],"held")

    def test_invalid_scanner_error_and_no_raw_path(self):
        self.scan.write_text(json.dumps({"documents":[{"path":"broken.pdf","status":"invalid",
                              "sha256":None,"signature":self.row["signature"],"error":"Invalid PDF header"}]}))
        row=review.handle({"action":"list"})["rows"][0]
        self.assertEqual(row["reason"],"Invalid PDF header")
        self.assertEqual(review.original({"action":"original","id":row["id"],"confirmed":True}),self.file.read_bytes())
        with self.assertRaises(ValueError):
            review.handle({"action":"preview","id":row["id"],"page":1,"path":"/etc/passwd"})
        with self.assertRaises(ValueError):
            review.handle({"action":"retry","id":row["id"],"confirmed":True})

if __name__=="__main__":
    unittest.main()
