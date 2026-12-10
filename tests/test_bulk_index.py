import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import bulk_index as b

class BulkTests(unittest.TestCase):
    def test_resume_reuse_and_manifest_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            root=folder/"MANUAL BOOK"
            root.mkdir()
            mount=folder
            while not os.path.ismount(mount):
                mount=mount.parent
            docs=[]
            for n in ("a","b"):
                data=b"%PDF-1.4\n"+n.encode()
                (root/(n+".pdf")).write_bytes(data)
                docs.append({"path":n+".pdf","sha256":hashlib.sha256(data).hexdigest(),"brand":"TEST","model":n,"approved":True})
            manifest=folder/"review.json"
            manifest.write_text(json.dumps({"schema":1,"documents":docs}))
            stage=folder/"stage.sqlite"
            live=folder/"production.sqlite"
            live.write_bytes(b"untouched")
            def interrupt(f,*args):
                if f.name=="b.pdf":
                    raise KeyboardInterrupt
                return iter([(1,"E-013 fixture","text")])
            with patch.dict(os.environ,{"MTK_INDEX_DB":str(live)}),patch.object(b.shutil,"which",return_value="/fake"):
                with patch.object(b.m,"extract",side_effect=interrupt):
                    with self.assertRaises(KeyboardInterrupt):
                        b.build(root,manifest,stage,mount)
                self.assertFalse(stage.exists())
                with sqlite3.connect(str(stage)+".work.sqlite") as c:
                    self.assertEqual(c.execute("SELECT count(*) FROM docs").fetchone()[0],1)
                original=manifest.read_text()
                manifest.write_text(original+"\n")
                with self.assertRaisesRegex(ValueError,"changed"):
                    b.build(root,manifest,stage,mount)
                manifest.write_text(original)
                with patch.object(b.m,"extract",return_value=iter([(1,"setting fixture","text")])) as extract:
                    result=b.build(root,manifest,stage,mount)
                    self.assertEqual(extract.call_count,1)
                self.assertEqual((result["documents"],result["resumed"],result["ready"]),(2,1,True))
                with patch.object(b.m,"extract",side_effect=AssertionError("must reuse")):
                    result=b.build(root,manifest,folder/"next.sqlite",mount,reuse=stage)
                self.assertEqual((result["documents"],result["reused"]),(2,2))
                with self.assertRaisesRegex(ValueError,"staging"):
                    b.build(root,manifest,live,mount)
                self.assertEqual(live.read_bytes(),b"untouched")
    def test_failure_does_not_publish(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            root=folder/"MANUAL BOOK"
            root.mkdir()
            mount=folder
            while not os.path.ismount(mount):
                mount=mount.parent
            file=root/"a.pdf"
            file.write_bytes(b"%PDF-1.4\nfixture")
            manifest=folder/"review.json"
            manifest.write_text(json.dumps({"schema":1,"documents":[{"path":"a.pdf","sha256":"a"*64,"approved":True}]}))
            stage=folder/"stage.sqlite"
            with patch.object(b.shutil,"which",return_value="/fake"):
                result=b.build(root,manifest,stage,mount)
            self.assertFalse(result["ready"])
            self.assertEqual(len(result["failures"]),1)
            self.assertFalse(stage.exists())
            self.assertTrue(Path(str(stage)+".work.sqlite").exists())
