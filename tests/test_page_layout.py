from pathlib import Path
import sys
import hashlib
import unittest
import tempfile
import json
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import page_layout as p
from test_reader import fixture_pdf


class PageLayoutTests(unittest.TestCase):
    def test_native_chinese(self):
        raw = """<doc><line><word xMin="0" yMin="10" xMax="30" yMax="20">电</word>
        <word xMin="30" yMin="10" xMax="60" yMax="20">压</word></line></doc>"""
        self.assertEqual(p.digital(raw.encode(), (100, 200)), [{"text":"电压", "bbox":[0,.05,.6,.1]}])

    def test_tsv_and_language_choice(self):
        data = "level\tblock_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n5\t1\t2\t3\t1\t2\t3\t4\t58\t编码器\n"
        blocks, uncertain = p.scanned(data.encode(), 100, 100)
        self.assertTrue(uncertain)
        self.assertEqual(blocks[0]["text"], "编码器")
        packs = {"eng","chi_sim","chi_tra","jpn","tha","vie"}
        for script, expected in [("Han","chi_sim+eng"),("Thai","tha+eng"),("Japanese","jpn+eng"),("Latin","eng")]:
            self.assertEqual(p.languages(packs,script,"eng",""),expected)
        self.assertEqual(p.languages(packs,"","eng","接続する"),"jpn+eng")
        with self.assertRaises(ValueError):
            p.languages({"eng"},"Han","eng","")

    def test_verified_pdf_real_extraction_and_ocr_dispatch(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"manuals"
            root.mkdir()
            pdf=root/"test.pdf"
            pdf.write_bytes(fixture_pdf())
            sha=hashlib.sha256(pdf.read_bytes()).hexdigest()
            manifest,db=Path(d)/"approved.json",Path(d)/"index.sqlite"
            manifest.write_text(json.dumps({"schema":1,"documents":[{"path":pdf.name,
                "sha256":sha,"approved":True,"brand":"JACK","model":"test"}]}))
            p.m.build(root,manifest,db)
            doc=hashlib.sha256(pdf.name.encode()).hexdigest()
            def get(page=1,force=False):
                return p.extract(doc,page,sha,"id",force,root,db)
            result=get()
            self.assertEqual(result["method"],"pdf-text")
            self.assertIn("E-013",result["blocks"][0]["text"])
            with patch.object(p,"ocr",return_value=([{"text":"电压","bbox":[0,0,.3,.5]}],False)):
                self.assertEqual(get(force=True)["blocks"][0]["term"],"tegangan")
            with self.assertRaises(ValueError):
                get(2)
            pdf.write_bytes(pdf.read_bytes()+b"\n")
            with self.assertRaises(ValueError):
                get()
