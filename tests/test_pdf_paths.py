"""Check host layout, model isolation and the reproducible operator with offline fixtures."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"deploy"))
import pdf_paths as p
import pdf_release
import pdf_pilot
import build_pdf_operator as builder


class PathTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.base=Path(t.name)
        self.user=SimpleNamespace(pw_uid=os.getuid() or 61411,pw_gid=os.getgid())
        app=self.base/"app"
        mount=self.base/"volume"
        data=mount/"mechanic-hub-data"
        for key,val in dict(APP=app,MOUNT=mount,DATA=data,CACHE=data/"cache",LOGS=data/"logs",
                            HOME=data/"ollama",LEGACY=mount/"multitek-pdf-ollama",
                            INDEX=data/"database/manuals.sqlite",MANUAL=mount/"port3/MANUAL BOOK").items():
            override=patch.object(p,key,val)
            override.start()
            self.addCleanup(override.stop)
        for d in (app,p.MANUAL,p.INDEX.parent,p.LOGS,p.CACHE):
            d.mkdir(mode=0o700,parents=True)
        p.INDEX.write_text("live")
        self.proc=self.base/"proc"
        self.task=self.proc/"849"
        self.task.mkdir(parents=True)
        (self.task/"cwd").symlink_to(app,target_is_directory=True)
        self.show=lambda unit,key:dict(MainPID="849",WorkingDirectory=str(app),User="mekanik")[key]
        self.env=dict(MTK_DATA_ROOT=p.DATA,MTK_MANUAL_ROOT=p.MANUAL,MTK_INDEX_DB=p.INDEX,PRIVATE="redact-me")

    def write_env(self):
        (self.task/"environ").write_bytes(b"\0".join(f"{k}={v}".encode() for k,v in self.env.items()))

    def test_live_process_path_mismatch_or_missing_cache(self):
        self.write_env()
        p.runtime(p.HUB,self.show,self.proc)
        with self.assertRaisesRegex(RuntimeError,"MTK_PDF_CACHE"):
            p.runtime(p.HUB,self.show,self.proc,enabled=True)
        self.env["MTK_PDF_CACHE"]=p.CACHE
        self.write_env()
        p.runtime(p.HUB,self.show,self.proc,enabled=True)
        for field in ("MTK_INDEX_DB","MTK_MANUAL_ROOT","MTK_DATA_ROOT"):
            previous=self.env[field]
            self.env[field]="/wrong"
            self.write_env()
            with self.assertRaisesRegex(RuntimeError,field) as caught:
                p.runtime(p.ADMIN,self.show,self.proc)
            self.assertNotIn("redact-me",str(caught.exception))
            self.env[field]=previous

    def test_checkout_path_and_running_user_must_match(self):
        for field in ("User","WorkingDirectory","MainPID"):
            fake=lambda u,k:("0" if k==field else self.show(u,k))
            with self.assertRaises(RuntimeError):p.runtime(p.HUB,fake,self.proc)
        (self.task/"cwd").unlink()
        (self.task/"cwd").symlink_to(self.base)
        with self.assertRaisesRegex(RuntimeError,"working directory"):p.runtime(p.HUB,self.show,self.proc)

    def test_check_paths_no_data_creation_or_permission_changes(self):
        with patch.object(p.os.path,"ismount",return_value=True),patch.object(p.pwd,"getpwnam",return_value=SimpleNamespace(pw_uid=os.getuid())),patch.object(p,"runtime") as runtime:
            before=p.DATA.stat().st_mode
            info=p.inspect_host(self.show)
            self.assertEqual(info["translation_cache"],str(p.CACHE))
            self.assertEqual(runtime.call_count,2)
            self.assertFalse(p.HOME.exists())
            self.assertEqual(before,p.DATA.stat().st_mode)
            p.CACHE.chmod(0o755)
            with self.assertRaisesRegex(RuntimeError,"private"):p.inspect_host(self.show)
            p.CACHE.rmdir()
            p.CACHE.symlink_to(p.LOGS)
            with self.assertRaisesRegex(RuntimeError,"symlink"):p.inspect_host(self.show)

    def test_pull_creates_only_private_leaf_and_reuses_it(self):
        self.assertFalse(p.model_home(self.user))
        before=p.DATA.stat().st_mode
        self.assertTrue(p.model_home(self.user,create=True))
        self.assertTrue(p.model_home(self.user))
        self.assertEqual(p.HOME.stat().st_mode&0o777,0o700)
        self.assertEqual(before,p.DATA.stat().st_mode)
        self.assertEqual(p.INDEX.read_text(),"live")
        (p.HOME/"models").symlink_to(p.CACHE)
        with self.assertRaisesRegex(RuntimeError,"subdirectory"):p.model_home(self.user)

    def test_legacy_store_and_link_block_creation(self):
        p.LEGACY.mkdir()
        with self.assertRaisesRegex(RuntimeError,"old model"):p.model_home(self.user,create=True)
        self.assertFalse(p.HOME.exists())
        p.LEGACY.rmdir()
        p.HOME.symlink_to(p.CACHE)
        with self.assertRaises(OSError):p.model_home(self.user,create=True)

    def test_missing_mount_blocks_preflight(self):
        with patch.object(p.os.path,"ismount",return_value=False):
            with self.assertRaisesRegex(RuntimeError,"mount missing"):p.inspect_host(self.show)


class OperatorTests(unittest.TestCase):
    def test_bind_only_model_store_and_existing_hub_cache(self):
        flags=pdf_pilot.properties({},150,600,False)
        self.assertIn("ProtectHome=tmpfs",flags)
        self.assertIn(f"BindPaths={p.HOME}:{p.PRIVATE}:norbind",flags)
        self.assertIn("WorkingDirectory="+str(p.PRIVATE),flags)
        self.assertNotIn("ReadWritePaths="+str(p.DATA),flags)
        self.assertIn(("MTK_PDF_CACHE="+str(p.CACHE)).encode(),pdf_release.flag("a"*64))
        self.assertNotIn(b"CacheDirectory=",pdf_release.FLAG)
        self.assertEqual(pdf_release.BASE,builder.BASE)

    def test_operator_reproducible_and_runnable_without_checkout(self):
        # A temporary Git repository also works when QA itself runs from git archive.
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            git=lambda *args:subprocess.check_output(["git","-C",str(d),*args])
            git("init","-q","-b","main")
            git("config","user.email","qa@localhost")
            git("config","user.name","QA")
            git("commit","-qm","base","--allow-empty")
            base=git("rev-parse","HEAD").decode().strip()
            (d/"deploy").mkdir()
            for file in ("pdf_paths.py","pdf_pilot.py","pdf_release.py","pdf_pull.py"):
                (d/"deploy"/file).write_bytes((ROOT/"deploy"/file).read_bytes())
            git("add","deploy")
            git("commit","-qm","tested")
            rev=git("rev-parse","HEAD").decode().strip()
            artifact=builder.build(git,rev,base)
            (d/"deploy/pdf_paths.py").write_text("unreviewed")
            self.assertEqual(artifact,builder.build(git,rev,base))
            with zipfile.ZipFile(io.BytesIO(artifact)) as z:
                self.assertIsNone(z.testzip())
                manifest=json.loads(z.read("reader-release.json"))
                self.assertEqual(manifest["pilot"],rev)
                self.assertEqual(manifest["sha256"]["deploy/pdf_paths.py"],hashlib.sha256(z.read("pdf_paths.py")).hexdigest())
            helper=d/"multitek-pdf"
            helper.write_bytes(artifact)
            owner=SimpleNamespace(pw_uid=os.getuid(),pw_gid=os.getgid())
            with patch.object(sys,"argv",[str(helper)]),patch.object(pdf_pilot,"GATE",d/"ready.json"), \
                 patch.object(os,"chown"):
                with pdf_pilot.pull_runtime(owner) as (launcher,report,fd):
                    self.assertEqual(launcher.read_bytes(),(ROOT/"deploy/pdf_pull.py").read_bytes())
                    self.assertTrue(Path(report).is_fifo())
                    self.assertEqual(launcher.stat().st_mode&0o777,0o640)
                self.assertFalse(launcher.parent.exists())
            version=subprocess.check_output([sys.executable,"-I",str(helper),"--version"],cwd="/").decode().split()
            self.assertEqual(version,[rev,git("rev-parse","HEAD^{tree}").decode().strip()])
            with self.assertRaises(ValueError):builder.build(git,"HEAD",base)
