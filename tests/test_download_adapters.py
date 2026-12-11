import json
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.robotparser import RobotFileParser
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import bulk_download as bulk
import download_adapters as adapters
import download_range as ranges

class AdapterTests(unittest.TestCase):
    def test_modes_and_fallback_order(self):
        for mode in ("auto","deep","direct","httrack","wget","scrapy","playwright","aria2"):
            req=bulk.request({"action":"bulk_create","url":"https://example.org/catalog?page=2","brand":"TEST BRAND","mode":mode,"confirmed":True})
            self.assertEqual(req["mode"],mode)
        j={"mode":"auto","adapters":list(bulk.DISCOVERY),"imported":0,"duplicate":0}
        self.assertTrue(bulk.pending_adapters(j))
        j["imported"]=1
        self.assertFalse(bulk.pending_adapters(j))
        j["mode"]="deep"
        self.assertTrue(bulk.pending_adapters(j))
        self.assertEqual(bulk.DISCOVERY,("httrack","wget","scrapy","playwright"))
        for value in ("https://example.org/a?token=secret","https://example.org/a?password=secret","https://example.org/a?redirect=https://127.0.0.1/"):
            with self.assertRaises(ValueError):bulk.url(value)

    def test_range_slice(self):
        self.assertEqual(adapters.range_slice("",10),(0,9,200))
        self.assertEqual(adapters.range_slice("bytes=3-",10),(3,9,206))
        self.assertEqual(adapters.range_slice("bytes=2-5",10),(2,5,206))
        for v in ("bytes=10-","bytes=7-2","bytes=-5","bytes=0-1,2-3"):
            with self.assertRaises(ValueError):adapters.range_slice(v,10)

    def test_relay_refuses_private_and_disallowed(self):
        with tempfile.TemporaryDirectory() as d:
            robot=RobotFileParser();robot.parse(["User-agent: *","Disallow: /private"])
            j={"host":"example.org","bytes":0}
            relay=adapters.Relay(None,j,"wget",Path(d),lambda *a:self.fail("remote called"),robot,"https://example.org/catalog")
            req=lambda value:{"url":value,"method":"GET","range":""}
            with self.assertRaises(ValueError):relay.response(req("https://127.0.0.1/a.pdf"))
            with self.assertRaises(ValueError):relay.response(req("https://else.org/a.pdf"))
            header,*_=relay.response(req("https://example.org/docs/a.pdf"))
            self.assertEqual(header["size"],0)
            self.assertIn("https://example.org/docs/a.pdf",relay.links)
            with self.assertRaises(bulk.Refusal):relay.response(req("https://example.org/private/a.pdf"))
            with self.assertRaises(bulk.Refusal):relay.response(req("https://example.org/docs/b.pdf"))

    def test_verified_chunks_survive_retry_and_etag_change(self):
        with tempfile.TemporaryDirectory() as d,patch.object(ranges,"CHUNK",4),patch.object(ranges,"private_dir",lambda p:p.mkdir(mode=0o700,exist_ok=True)):
            root=Path(d);vault=root/"vault";vault.mkdir()
            data=b"abcdefghij";tag=['"v1"'];calls=[]
            def copy(src,dst):
                value=src.read_bytes();dst.write_bytes(value);return hashlib.sha256(value).hexdigest()
            p=SimpleNamespace(VAULT=vault,read=lambda f,default:json.loads(f.read_text()) if f.exists() else default,atomic=lambda f,o:f.write_text(json.dumps(o)),copy_checked=copy,health=SimpleNamespace(digest=lambda f:hashlib.sha256(f.read_bytes()).hexdigest()))
            j={"id":"a"*32,"host":"example.org","bytes":0}
            def request(self,start,end,validator=None):
                calls.append((start,end));f=root/"response";f.write_bytes(data[start:end+1])
                return f,len(data),tag[0],"application/pdf"
            with patch.object(ranges.Transfer,"request",request):
                t=ranges.Transfer(p,j,"https://example.org/a.pdf",root,None,None)
                self.assertTrue(t.probe());t.piece(0)
                again=ranges.Transfer(p,j,t.url,root,None,None)
                self.assertTrue(again.probe())
                part=again.cache/"0.part"
                actual_lstat=Path.lstat
                # Only simulate ownership of this exact fixture file. The real
                # mode, type, size and content/hash checks are still exercised.
                def part_owner(uid):
                    def lstat(path,*args,**kwargs):
                        st=actual_lstat(path,*args,**kwargs)
                        if path==part:
                            return SimpleNamespace(st_mode=st.st_mode,st_size=st.st_size,st_uid=uid)
                        return st
                    return lstat
                with patch.object(Path,"lstat",part_owner(65534)):
                    with self.assertRaisesRegex(ValueError,"Unsafe cache part"):
                        again.piece(0)
                with patch.object(Path,"lstat",part_owner(0)):
                    part.chmod(0o640)
                    with self.assertRaisesRegex(ValueError,"Unsafe cache part"):
                        again.piece(0)
                    part.chmod(0o600)
                    again.piece(0)
                    self.assertEqual(calls.count((0,3)),1)
                    # A changed chunk is never silently reused.
                    part.write_bytes(b"xxxx")
                    again.piece(0)
                    self.assertEqual(calls.count((0,3)),2)
                    self.assertEqual(part.read_bytes(),data[:4])
                again.piece(4);again.piece(8)
                final=root/"final";final.write_bytes(data);again.verify(final)
                final.write_bytes(b"abcdefghix")
                with self.assertRaises(ValueError):again.verify(final)
                tag[0]='"v2"'
                changed=ranges.Transfer(p,j,t.url,root,None,None)
                changed.probe();changed.piece(0)
                self.assertEqual(calls.count((0,3)),3)
