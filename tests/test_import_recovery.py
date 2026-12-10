import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import import_recovery as r

class RecoveryImportTest(unittest.TestCase):
    def test_plan_apply_no_overwrite_and_duplicate(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);root=base/"manuals";root.mkdir()
            source=base/"recovery";source.mkdir()
            folder=source/"A4/Instruction";folder.mkdir(parents=True)
            raw=b"%PDF-1.4\nsynthetic\n%%EOF\n"
            (folder/"new.pdf").write_bytes(raw)
            (folder/"dup.pdf").write_bytes(raw)
            old=root/"JACK/A4/Instruction";old.mkdir(parents=True)
            (old/"existing.pdf").write_bytes(b"%PDF-1.4\nold")
            (folder/"existing.pdf").write_bytes(raw+b"changed")
            with patch.object(r,"recovery_roots",return_value={"JACK":(source,Path("JACK"))}),patch.object(r.a,"MOUNT",base),patch.object(r,"known",side_effect=lambda: (set(),set())),patch.object(r,"validate",return_value=True):
                plan=r.plan(root,"JACK")
                self.assertEqual(len(plan["documents"]),1)
                self.assertEqual({x["reason"] for x in plan["skipped"]},{"duplicate_same_model","replacement_required"})
                # A genuine duplicate introduced after planning must still block import.
                candidate=plan["documents"][0]
                with patch.object(r,"known",side_effect=lambda: (set(),{r.scope(candidate["path"],candidate["sha256"])})):
                    with self.assertRaisesRegex(ValueError,"Duplicate now exists"):
                        r.apply(root,plan)
                self.assertFalse((root/candidate["path"]).exists())
                rows=r.apply(root,plan)
                self.assertEqual((root/rows[0]["path"]).read_bytes(),raw)
                self.assertEqual((old/"existing.pdf").read_bytes(),b"%PDF-1.4\nold")
                (root/rows[0]["path"]).write_bytes(b"%PDF-1.4\nmodified")
                with self.assertRaises(ValueError):
                    r.apply(root,plan)
    def test_symlink_and_path_escape(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"JACK").symlink_to(root,target_is_directory=True)
            for rel in ("JACK/A.pdf","../A.pdf","/A.pdf"):
                with self.assertRaises(ValueError):
                    r.destination(root,rel)
