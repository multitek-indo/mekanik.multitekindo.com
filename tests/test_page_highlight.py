import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from page_highlight import parse_bbox,parse_tsv,find_boxes,page_dimensions

class HighlightTest(unittest.TestCase):
    def test_native_exact_word_and_coordinates(self):
        raw=b'<html xmlns="http://www.w3.org/1999/xhtml"><body><doc><page width="200" height="400"><flow><block><line><word xMin="10" yMin="20" xMax="50" yMax="30">resistor</word><word xMin="60" yMin="20" xMax="110" yMax="30">resistors</word><word xMin="120" yMin="20" xMax="150" yMax="30">RESISTOR,</word></line></block></flow></page></doc></body></html>'
        self.assertEqual(parse_bbox(raw,"resistor"),{"boxes":[[.05,.05,.25,.075],[.6,.05,.75,.075]],"ratio":2.0,"method":"text"})
    def test_exact_code_and_split_printed_code(self):
        line=[("E007",0,0,20,10),("E",30,0,40,10),("-",42,0,45,10),("07",47,0,57,10),("E07",60,0,80,10)]
        self.assertEqual(find_boxes([line],"E-07",100,100),[[.3,0,.57,.1],[.6,0,.8,.1]])
        self.assertEqual(find_boxes([[("U170",0,0,20,10),("U17",30,0,50,10)]],"U17",100,100),[[.3,0,.5,.1]])
    def test_ocr_geometry(self):
        raw=b'level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n5\t1\t1\t1\t1\t1\t10\t20\t30\t10\t94\tresistor\n5\t1\t1\t1\t1\t2\t50\t20\t30\t10\t10\tresistor\n'
        self.assertEqual(parse_tsv(raw,"resistor",100,200),{"boxes":[[.1,.1,.4,.15]],"ratio":2.0,"method":"ocr"})

    def test_rotated_page_dimensions_match_rendered_orientation(self):
        info=b"Page    2 size:  600 x 400 pts\nPage    2 rot:   90\n"
        self.assertEqual(page_dimensions(info),(400.0,600.0))
        raw=b'<html><page width="600" height="400"><line><word xMin="300" yMin="450" xMax="320" yMax="500">resistor</word></line></page></html>'
        self.assertEqual(parse_bbox(raw,"resistor",page_dimensions(info))["boxes"],[[.75,.75,.8,.833333]])
