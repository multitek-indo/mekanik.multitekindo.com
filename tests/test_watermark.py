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
