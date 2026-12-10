import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"

def fixture_pdf():
    stream = b"BT /F1 18 Tf 30 80 Td (E-013 Test) Tj ET\n"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 100] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length "+str(len(stream)).encode()+b" >>\nstream\n"+stream+b"endstream",
    ]
    pdf = b"%PDF-1.4\n"
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += str(i).encode()+b" 0 obj\n"+obj+b"\nendobj\n"
    xref = len(pdf)
    pdf += b"xref\n0 6\n0000000000 65535 f \n"
    for offset in offsets[1:]:
        pdf += f"{offset:010d} 00000 n \n".encode()
    return pdf + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n"+str(xref).encode()+b"\n%%EOF\n"

@unittest.skipUnless(sys.platform.startswith("linux") and all(shutil.which(x) for x in ("pdftoppm","pdftotext","pdfinfo")), "Linux + Poppler required")
class ReaderTests(unittest.TestCase):
    def test_real_pdf_render_and_rejection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "MANUAL BOOK"
            root.mkdir()
            file = root / "approved.pdf"
            file.write_bytes(fixture_pdf())
            (root / "private.pdf").write_bytes(fixture_pdf())
            manifest = Path(directory) / "review.json"
            db = Path(directory) / "index.sqlite"
            manifest.write_text(json.dumps({"schema":1,"documents":[{"path":"approved.pdf","sha256":hashlib.sha256(file.read_bytes()).hexdigest(),"brand":"TEST","model":"TEST","approved":True}]}))
            env = {**os.environ,"MTK_MANUAL_ROOT":str(root),"MTK_INDEX_DB":str(db)}
            def run(script,*args):
                return subprocess.run([sys.executable,str(SCRIPTS/script),*args],env=env,capture_output=True,timeout=60)
            index = run("manual_index.py","index","--approval",str(manifest))
            self.assertEqual(index.returncode,0,index.stderr)
            self.assertEqual(json.loads(index.stdout)["documents"],1)
            doc = json.loads(run("manual_index.py","catalog").stdout)["documents"][0]
            self.assertEqual(doc["url"],"api/page/"+doc["id"])
            image = run("render_page.py",doc["id"],"1")
            self.assertEqual(image.returncode,0,image.stderr)
            self.assertTrue(image.stdout.startswith(b"\x89PNG\r\n\x1a\n"))
            cover = run("render_page.py",doc["id"],"1","cover")
            self.assertEqual(cover.returncode,0,cover.stderr)
            self.assertTrue(cover.stdout.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertLessEqual(max(int.from_bytes(cover.stdout[16:20],"big"),int.from_bytes(cover.stdout[20:24],"big")),360)
            for doc_id,page in [(doc["id"],"2"),(hashlib.sha256(b"private.pdf").hexdigest(),"1")]:
                self.assertEqual(run("render_page.py",doc_id,page).returncode,2)
            file.write_bytes(file.read_bytes()+b"\nchanged")
            self.assertEqual(run("render_page.py",doc["id"],"1").returncode,2)
