from io import BytesIO
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from render_page import watermark

class WatermarkTest(unittest.TestCase):
    def test_visible_watermark_and_footer(self):
        from PIL import Image
        raw=BytesIO()
        Image.new("RGB",(800,1000),"white").save(raw,format="PNG")
        with Image.open(BytesIO(watermark(raw.getvalue()))) as out:
            self.assertEqual(out.width,800)
            self.assertGreater(out.height,1000)
            self.assertNotEqual(out.getpixel((0,1001)),(255,255,255))
            self.assertNotEqual(out.crop((0,0,800,1000)).getextrema(),((255,255),(255,255),(255,255)))
        with Image.open(BytesIO(watermark(raw.getvalue(),True))) as cover:
            self.assertGreater(cover.height,1000)

    def test_raw_ppm_and_png_produce_identical_watermark(self):
        from PIL import Image
        im=Image.new("RGB",(360,240),(217,218,219))
        for cover in (False,True):
            ppm,png=BytesIO(),BytesIO()
            im.save(ppm,format="PPM")
            im.save(png,format="PNG")
            self.assertEqual(watermark(ppm.getvalue(),cover),watermark(png.getvalue(),cover))
