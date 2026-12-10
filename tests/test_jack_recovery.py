import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from recover_jack import normalize_url,safe_name

class JackRecoveryTest(unittest.TestCase):
    def test_unicode_spaces_and_existing_encoding(self):
        self.assertEqual(normalize_url("https://kb.chinajack.com/InitDir/中 A+%20.pdf"),"https://kb.chinajack.com/InitDir/%E4%B8%AD%20A+%20.pdf")
        self.assertEqual(normalize_url("/InitDir2/文.pdf"),"https://kb.chinajack.com/InitDir2/%E6%96%87.pdf")
    def test_reject_external_or_traversal_names(self):
        for u in ("https://example.org/file.pdf","http://kb.chinajack.com/a.pdf","https://user:pass@kb.chinajack.com/a.pdf"):
            with self.assertRaises(ValueError):
                normalize_url(u)
        for name in ("..",".",""):
            with self.assertRaises(ValueError):
                safe_name(name)
        self.assertEqual(safe_name("A/B"),"A-B")
