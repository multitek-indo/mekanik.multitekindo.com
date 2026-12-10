import tempfile
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from admin_credentials import Credentials

class CredentialTests(unittest.TestCase):
    def test_bootstrap_rotation_and_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"password.json"
            old="a"*32
            new="b"*8
            store=Credentials(path,old)
            self.assertTrue(store.verify(old))
            self.assertFalse(store.verify(new))
            with self.assertRaises(ValueError):
                store.change("wrong-password-123",new)
            with self.assertRaises(ValueError):
                store.change(old,"1234567")
            with self.assertRaises(ValueError):
                store.change(old,old)
            store.change(old,new)
            self.assertFalse(store.verify(old))
            self.assertTrue(store.verify(new))
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
            self.assertNotIn(new,path.read_text())
            restored=Credentials(path,old)
            self.assertTrue(restored.verify(new))
            self.assertFalse(restored.verify(old))
    def test_invalid_store_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"password.json"
            path.write_text("{}")
            with self.assertRaises(ValueError):
                Credentials(path,"a"*32)
