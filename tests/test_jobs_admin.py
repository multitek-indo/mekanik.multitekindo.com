import io
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from unittest.mock import patch
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import jobs_admin as a
import job_poster as p
import maintenance

class JobAdminTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.folder=Path(d.name);self.folder.chmod(0o700)
        self.db=self.folder/"jobs.sqlite"
        source=(Path(__file__).resolve().parents[1]/"js/jobs.js").read_text()
        schema=source.split("const SCHEMA=String.raw"+chr(96),1)[1].split(chr(96)+";",1)[0]
        with closing(sqlite3.connect(self.db)) as c:
            c.executescript(schema)
            now=int(time.time()*1000)
            c.execute("INSERT INTO jobs VALUES(?,?,?,'active',?,?,?,?,?,?,?,?,?)",
                      ("a"*32,now,now+86400000,"PT QA","","","","","Mekanik","",b"poster","fp"))
            c.execute("INSERT INTO settings VALUES('identity_secret',?)",("a"*64,))
            c.execute("INSERT INTO blocks VALUES(?,?,?,?,?,?,?)",("b"*64,"ip",now+86400000,"Spam",now,now,1))
            c.execute("INSERT INTO attempts VALUES(?,?,?)",(now,"b"*64,"c"*64))
            c.commit()
        self.db.chmod(0o600)
        env=patch.dict(os.environ,{"MTK_JOBS_DB":str(self.db)});env.start();self.addCleanup(env.stop)

    def test_moderation_and_report_do_not_disclose_secret_or_poster(self):
        x=a.handle("list",{"page":1})
        self.assertEqual(x["active"],1)
        self.assertEqual(x["rows"][0]["has_poster"],1)
        self.assertNotIn("poster",x["rows"][0]);self.assertNotIn("identity_secret",x)
        self.assertEqual(x["blocks"][0]["kind"],"ip")
        with self.assertRaises(ValueError):a.handle("manage",{"id":"a"*32,"action":"delete","confirm":False})
        a.handle("manage",{"id":"a"*32,"action":"hide","confirm":True})
        self.assertEqual(a.handle("list",{"page":1})["active"],0)
        a.handle("manage",{"id":"a"*32,"action":"show","confirm":True})
        self.assertEqual(a.handle("list",{"page":1})["active"],1)
        a.handle("manage",{"id":"a"*32,"action":"delete","confirm":True})
        self.assertEqual(a.handle("list",{"page":1})["total"],0)

    def test_unblock_preserves_report_and_global_count(self):
        a.handle("unblock",{"actor":"b"*64,"confirm":True})
        with closing(sqlite3.connect(self.db)) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM attempts").fetchone()[0],1)
            self.assertEqual(c.execute("SELECT ip FROM attempts").fetchone()[0],"")
            self.assertLessEqual(c.execute("SELECT until FROM blocks").fetchone()[0],int(time.time()*1000))
        with self.assertRaises(ValueError):a.handle("unblock",{"actor":"global","confirm":True})

    def test_donation_requires_https_and_can_be_disabled(self):
        for url in ("javascript:alert(1)","http://example.org","https://user:pass@example.org","https://example.org\\@evil.test"):
            with self.assertRaises(ValueError):a.handle("donation",{"url":url,"confirm":True})
        a.handle("donation",{"url":"https://example.org/coffee","confirm":True})
        self.assertEqual(a.handle("list",{"page":1})["donation_url"],"https://example.org/coffee")
        a.handle("donation",{"url":"","confirm":True})
        self.assertEqual(a.handle("list",{"page":1})["donation_url"],"")

    def test_daily_snapshot_contains_jobs(self):
        live=self.folder/"manuals.sqlite"
        with closing(sqlite3.connect(live)) as c:
            c.execute("CREATE TABLE demo(x)");c.commit()
        with patch.object(maintenance.shutil,"disk_usage",return_value=type("Disk",(),{"free":10*1024**3})()):
            result=maintenance.backup(live,self.folder/"review.sqlite",self.folder/"scheduled",jobs=self.db)
        dest=self.folder/"scheduled"/result["date"]/"jobs.sqlite"
        with closing(sqlite3.connect(dest)) as c:
            self.assertEqual(c.execute("PRAGMA quick_check").fetchone()[0],"ok")
            self.assertEqual(c.execute("SELECT count(*) FROM jobs").fetchone()[0],1)

class PosterTests(unittest.TestCase):
    def test_reencode_and_strip_metadata(self):
        raw=io.BytesIO()
        im=Image.new("RGB",(2000,1000),"blue")
        exif=im.getexif();exif[270]="PRIVATE"
        im.save(raw,format="JPEG",exif=exif)
        data=p.clean(raw.getvalue())
        self.assertLessEqual(len(data),p.MAX_OUTPUT)
        with Image.open(io.BytesIO(data)) as out:
            self.assertEqual(out.format,"JPEG")
            self.assertLessEqual(max(out.size),1800)
            self.assertFalse(out.getexif())
    def test_invalid_svg_gif_and_oversize_rejected(self):
        for data in (b"<svg/>",b"x"*(p.MAX_INPUT+1)):
            with self.assertRaises(Exception):p.clean(data)
        raw=io.BytesIO();Image.new("RGB",(10,10)).save(raw,format="GIF")
        with self.assertRaises(Exception):p.clean(raw.getvalue())
