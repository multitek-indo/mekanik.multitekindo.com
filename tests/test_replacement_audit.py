import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import replacement_audit as r
import manual_index as m
import bulk_index as bulk
import incremental as inc

class ReplacementAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.root=self.base/"manuals";self.root.mkdir()
        self.source=self.base/"recovery";self.source.mkdir()
        self.inventory=self.base/"inventory";self.inventory.mkdir()
        self.live=self.base/"manuals.sqlite"
        self.rel="JACK/A4/Instruction/a.pdf"
        self.srel="A4/Instruction/a.pdf"
        self.old=self.root/self.rel;self.old.parent.mkdir(parents=True)
        self.new=self.source/self.srel;self.new.parent.mkdir(parents=True)
        self.old.write_bytes(b"%PDF-1.4 old incomplete")
        self.new.write_bytes(b"%PDF-1.4 new complete %%EOF")
        with closing(sqlite3.connect(self.live)) as c:
            c.executescript(m.SCHEMA+bulk.EXTRA+inc.LEDGER)
            sha=m.digest(self.old)
            c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      ("a"*64,self.rel,"JACK","A4","a",*m.signature(self.old.stat()),sha,1,1,"qa"))
            c.execute("INSERT INTO bulk_done VALUES(?,?,?,?,?,?)",
                      (self.rel,*m.signature(self.old.stat()),"indexed"))
            c.commit()

    def plan(self,rows=None):
        path=self.inventory/"recovery-jack-20261210-192629.json"
        data={"schema":1,"brand":"JACK","skipped":rows if rows is not None else
              [{"reason":"replacement_required","path":self.rel,"source":self.srel},
               {"reason":"already_present","path":"ignored","source":"ignored"}]}
        raw=json.dumps(data).encode()
        path.write_bytes(raw)
        return path,hashlib.sha256(raw).hexdigest()

    def successful_parser(self):
        return patch.object(r.subprocess,"run",return_value=subprocess.CompletedProcess([],0,"Pages: 4\n",""))

    def test_plan_sha_and_only_replacement_rows(self):
        path,sha=self.plan()
        self.assertEqual(r.read_plan(self.inventory,path,sha),("JACK",{self.rel:self.srel}))
        with self.assertRaises(ValueError):r.read_plan(self.inventory,path,"0"*64)
        with self.assertRaises(ValueError):r.read_plan(self.base,path,sha)
        path,sha=self.plan([{"reason":"replacement_required","source":"other.pdf","path":self.rel}])
        with self.assertRaises(ValueError):r.read_plan(self.inventory,path,sha)

    def test_structure_and_valid_difference(self):
        with self.successful_parser():
            old=r.inspect_pdf(self.root,self.rel);new=r.inspect_pdf(self.source,self.srel)
            self.assertEqual(old["state"],"invalid_structure")
            self.assertEqual(old["reason"],"missing_eof")
            self.assertEqual(new["state"],"valid")
            self.assertEqual(new["pages"],4)
            self.assertEqual(new["sha256"],hashlib.sha256(self.new.read_bytes()).hexdigest())
            self.old.write_bytes(b"%PDF-1.4 old complete %%EOF")
            old=r.inspect_pdf(self.root,self.rel)
            self.assertEqual(r.compare(old,new,None,None,False),"different_valid_pdf")
            self.assertEqual(r.compare(new,new,None,None,False),"identical")

    def test_unreadable_encrypted_timeout_and_symlink_not_automatic_candidates(self):
        with patch.object(r.subprocess,"run",side_effect=subprocess.TimeoutExpired("pdfinfo",45)):
            self.assertEqual(r.inspect_pdf(self.source,self.srel)["state"],"inconclusive")
        with patch.object(r.subprocess,"run",return_value=subprocess.CompletedProcess([],1,"","Incorrect password")):
            self.assertEqual(r.inspect_pdf(self.source,self.srel)["reason"],"encrypted_or_password")
        link=self.source/"link.pdf";link.symlink_to(self.new)
        self.assertEqual(r.inspect_pdf(self.source,"link.pdf")["state"],"unavailable")
        self.assertEqual(r.inspect_pdf(self.source,"../manuals/a.pdf")["state"],"unavailable")

    def test_audit_never_mutates_index_sources_or_jobs(self):
        files=[self.live,self.old,self.new]
        before={p:p.read_bytes() for p in files}
        with self.successful_parser():
            result=r.audit(self.root,self.source,self.live,"JACK",{self.rel:self.srel},"a"*64)
        self.assertEqual(result["counts"],{"indexed_replacement_review":1})
        self.assertFalse(result["index_changed"])
        self.assertTrue(result["rows"][0]["index_matches_original"])
        self.assertEqual({p:p.read_bytes() for p in files},before)
        self.assertFalse((self.base/"incremental-job.json").exists())
        self.assertEqual(r.compare(result["rows"][0]["original"],result["rows"][0]["recovery"],None,"duplicate",False),"duplicate_or_shared_index_review")

    def test_report_is_read_only_and_marks_changed_index(self):
        with self.successful_parser():
            result=r.audit(self.root,self.source,self.live,"JACK",{self.rel:self.srel},"a"*64)
        r.atomic_json(self.inventory/r.REPORT_NAMES["JACK"],result)
        out=r.report_status(self.inventory,self.live)
        self.assertEqual(len(out),1)
        self.assertFalse(out[0]["stale"])
        self.assertNotIn("sha256",json.dumps(out))
        with closing(sqlite3.connect(self.live)) as c:
            c.execute("UPDATE docs SET title='updated'")
            c.commit()
        self.assertTrue(r.report_status(self.inventory,self.live)[0]["stale"])
        (self.inventory/r.REPORT_NAMES["JACK"]).write_text("{broken")
        self.assertEqual(r.report_status(self.inventory,self.live),[])
