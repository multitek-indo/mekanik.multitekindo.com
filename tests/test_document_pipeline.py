import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import document_health as h
import document_pipeline as p
import document_pipeline_admin as admin

def result(code=0,out=b"",err=b""):
    return SimpleNamespace(returncode=code,stdout=out,stderr=err)

class HealthTests(unittest.TestCase):
    def test_valid_and_encrypted_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"original.pdf";f.write_bytes(b"%PDF-1.7\nfixture")
            def run(args,limit):
                if args[0]=="pdfinfo":return result(out=b"Pages: 1\nEncrypted: no\n")
                return result()
            self.assertEqual(h.normalize(f,Path(d),run),(f,1,"VALID"))
            with self.assertRaisesRegex(h.Hold,"PERMISSION"):
                h.inspect(f,lambda a,b:result(out=b"Pages: 1\nEncrypted: yes\n"))
            with self.assertRaisesRegex(h.Hold,"PERMISSION"):
                h.inspect(f,lambda a,b:result(1,err=b"Incorrect password"))
            with self.assertRaises(RuntimeError):
                h.inspect(f,lambda a,b:result(1,err=b"Permission denied"))

    def test_linearization_normalization_and_render_comparison(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);src=folder/"original.pdf";src.write_bytes(b"%PDF-1.7\nfixture")
            def run(args,limit):
                if args[0]=="pdfinfo":return result(out=b"Pages: 1\nEncrypted: no\n")
                if args[0]=="qpdf":
                    if args[1]=="--check":
                        return result(3,err=b"WARNING: hint table mismatch\n") if args[2]==str(src) else result()
                    Path(args[2]).write_bytes(b"%PDF-1.7\nnormalized");return result()
                if args[0]=="pdftotext":return result(out=b"text")
                if args[0]=="pdftoppm":
                    Path(args[-1]+".png").write_bytes(b"\x89PNG\r\n\x1a\nsame");return result()
                raise AssertionError(args)
            candidate,pages,kind=h.normalize(src,folder,run)
            self.assertEqual((pages,kind),(1,"NORMALIZED"))
            self.assertNotEqual(h.digest(src),h.digest(candidate))
            self.assertEqual(src.read_bytes(),b"%PDF-1.7\nfixture")
            def changed(args,limit):
                r=run(args,limit)
                if args[0]=="pdftoppm" and args[-1].endswith("after"):
                    Path(args[-1]+".png").write_bytes(b"\x89PNG\r\n\x1a\nchanged")
                return r
            with self.assertRaisesRegex(h.Hold,"RENDER_CHANGED"):
                h.normalize(src,folder,changed)
            def other(args,limit):
                if args[:2]==["qpdf","--check"]:return result(3,err=b"WARNING: corrupt stream\n")
                return run(args,limit)
            with self.assertRaisesRegex(h.Hold,"OTHER_QPDF"):
                h.normalize(src,folder,other)

class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.source=self.root/"manuals";self.source.mkdir()
        self.data=self.root/"data";self.data.mkdir()
        self.db=self.data/"database";self.db.mkdir()
        (self.data/"inventory").mkdir()
        (self.data/"inventory/full-approved.json").write_text(json.dumps({"schema":1,"documents":[{"path":"A/old.pdf","approved":True}]}))
        (self.db/".incremental.lock").touch();(self.db/".bulk-index.lock").touch()
        with sqlite3.connect(self.db/"manuals.sqlite") as c:
            c.execute("create table docs(rel text)")
            c.execute("insert into docs values('A/published.pdf')")
        patcher=patch.multiple(p,ROOT=self.source,DATA=self.data,DB=self.db)
        patcher.start();self.addCleanup(patcher.stop)

    def test_guard_blocks_approved_published_and_active_batch(self):
        for rel in ("A/old.pdf","A/published.pdf"):
            with self.assertRaises(p.Busy):
                with p.index_guard(rel):self.fail("protected")
        with p.index_guard("A/new.pdf"):pass
        (self.db/"incremental-job.json").write_text('{"status":"building"}')
        with self.assertRaises(p.Busy):
            with p.index_guard("A/new.pdf"):self.fail("active")

    def test_safe_path_copy_and_no_overwrite(self):
        (self.source/"A").mkdir()
        f=self.source/"A/file.pdf";f.write_bytes(b"fixture")
        dest=self.root/"copy.pdf"
        self.assertEqual(p.copy_checked(f,dest),h.digest(f))
        with self.assertRaises(FileExistsError):p.copy_checked(f,dest)
        (self.source/"A/link.pdf").symlink_to(f)
        for rel in ("../escape.pdf","private/a.pdf","A/link.pdf","/etc/passwd"):
            with self.assertRaises(ValueError):p.path_for(rel)
        with self.assertRaises(OSError):p.copy_checked(self.source/"A/link.pdf",self.root/"bad.pdf")
        self.assertEqual(f.read_bytes(),b"fixture")

    def test_quarantine_preserves_original_and_refuses_changed_or_indexed_file(self):
        (self.source/"A").mkdir()
        vault=self.root/"vault";vault.mkdir();(vault/"originals").mkdir();(vault/"incoming").mkdir()
        f=self.source/"A/new.pdf";f.write_bytes(b"%PDF-1.7 fixture")
        sha=h.digest(f);signature=h.sig(f);key=p.ident("A/new.pdf",sha)
        state={"records":{key:{"id":key,"path":"A/new.pdf","status":"QUARANTINE_PENDING","reason":"broken","sha":sha}},"sources":{}}
        with patch.multiple(p,VAULT=vault,STATE=state),patch.object(p,"save"):
            with self.assertRaises(p.Busy):
                p.replace_source(key,"A/new.pdf",sha,[0,"0","0","0"])
            self.assertTrue(f.exists())
            ident=hashlib.sha256(json.dumps(["A/new.pdf",[sha,signature]],ensure_ascii=True,separators=(",",":")).encode()).hexdigest()
            decision=self.db/"auto-index-state.json"
            decision.write_text(json.dumps({"decisions":{ident:{"action":"keep"}}}))
            self.assertTrue(p.keep_requested("A/new.pdf",sha,signature))
            with self.assertRaisesRegex(p.Busy,"retain original"):
                p.replace_source(key,"A/new.pdf",sha,signature)
            self.assertTrue(f.exists())
            self.assertFalse((vault/"originals"/(key+".pdf")).exists())
            decision.unlink()
            p.replace_source(key,"A/new.pdf",sha,signature)
            self.assertFalse(f.exists())
            self.assertEqual(h.digest(vault/"originals"/(key+".pdf")),sha)
            self.assertEqual(state["records"][key]["status"],"QUARANTINED")
            with self.assertRaises(p.Busy):
                p.replace_source(key,"A/published.pdf",sha,signature)

    def test_registered_source_scope(self):
        self.assertEqual(p.registered_url("https://example.org/a.pdf").hostname,"example.org")
        for u in ("http://example.org","https://a:b@example.org","https://example.org:22/a","https://example.org/a#x"):
            with self.assertRaises(ValueError):p.registered_url(u)
        parser=p.Links("https://example.org/product","example.org")
        parser.feed('<a href="/a.pdf" download="manual.pdf">ok</a><a href="https://elsewhere.org/b.pdf">no</a>')
        self.assertEqual(parser.links,{"https://example.org/a.pdf":"manual.pdf"})

class AdminQueueTests(unittest.TestCase):
    def test_confirmed_restore_request_and_no_free_paths(self):
        with tempfile.TemporaryDirectory() as d,patch.object(admin,"CONTROL",Path(d)):
            root=Path(d);(root/"requests").mkdir()
            ident="a"*64
            (root/"status.json").write_text(json.dumps({"schema":1,"rows":[{"id":ident,"path":"A/x.pdf","status":"QUARANTINED","backup":True}],"counts":{},"sources":[]}))
            self.assertEqual(admin.handle({"action":"list"})["total"],1)
            for req in ({"action":"restore","id":ident,"confirmed":False},{"action":"restore","id":"../x","confirmed":True},{"action":"restore","id":ident,"confirmed":True,"path":"/etc/passwd"}):
                with self.assertRaises(ValueError):admin.handle(req)
            req={"action":"restore","id":ident,"confirmed":True}
            self.assertTrue(admin.handle(req)["queued"])
            self.assertEqual(json.loads((root/"requests"/(ident+".json")).read_text()),{"action":"restore","id":ident})
            with self.assertRaises(ValueError):admin.handle(req)
            with self.assertRaises(ValueError):admin.download({"action":"download","id":ident,"kind":"original","confirmed":True})
