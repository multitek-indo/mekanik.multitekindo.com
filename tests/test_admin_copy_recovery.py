import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import admin_copy_recovery as r

class AdminCopyTests(unittest.TestCase):
    def test_copy_idempotent_and_conflict(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);src=base/"recovery";dst=base/"manuals"
            (src/"A4").mkdir(parents=True);(dst/"JACK/A4").mkdir(parents=True)
            raw=b"%PDF-1.4\nsample\n%%EOF\n"
            (src/"A4/a.pdf").write_bytes(raw)
            row={"source":"A4/a.pdf","path":"JACK/A4/a.pdf","sha256":hashlib.sha256(raw).hexdigest(),"bytes":len(raw)}
            with patch.object(r,"ROOT",dst):
                self.assertTrue(r.copy_one(src,row,os.getuid(),os.getgid()))
                target=dst/row["path"]
                self.assertEqual(target.read_bytes(),raw)
                self.assertFalse(r.copy_one(src,row,os.getuid(),os.getgid()))
                target.write_bytes(raw+b"changed")
                with self.assertRaises(ValueError):r.copy_one(src,row,os.getuid(),os.getgid())
                self.assertEqual(target.read_bytes(),raw+b"changed")
    def test_symlink_and_traversal(self):
        for name in ("../a.pdf","/a.pdf","A/../a.pdf","software/a.pdf","A//a.pdf"):
            with self.assertRaises(ValueError):r.parts(name)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"link").symlink_to(root,target_is_directory=True)
            with self.assertRaises(OSError):
                with r.parent_fd(root,"link/a.pdf"):pass
