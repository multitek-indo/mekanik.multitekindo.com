import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.robotparser import RobotFileParser

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import bulk_download as b
import document_pipeline_admin as admin

class BulkTests(unittest.TestCase):
    def test_strict_public_url_and_request(self):
        for value in ("http://example.org/a","https://localhost/a","https://127.0.0.1/a","https://169.254.169.254/a","https://example.org:443/a","https://a:b@example.org/a","https://example.org/a?token=x","https://example.org/a#x","https://example.org/%2e%2e/a","https://foo.local/a","https://example.org/%0a"):
            with self.subTest(value=value),self.assertRaises(ValueError):b.url(value)
        self.assertEqual(b.url("https://example.org/a%20b.pdf"),"https://example.org/a%20b.pdf")
        with self.assertRaises(ValueError):b.url("https://other.org/a","example.org")
        req={"action":"bulk_create","url":"https://example.org/download","brand":"Hikari","mode":"auto","confirmed":True}
        self.assertEqual(b.request(req)["brand"],"HIKARI")
        for bad in ({**req,"confirmed":False},{**req,"brand":"../escape"},{**req,"command":"httrack"}):
            with self.assertRaises(ValueError):b.request(bad)

    def test_pinned_curl_and_no_fallback_after_denial(self):
        with tempfile.TemporaryDirectory() as d,patch.object(b.time,"sleep"):
            target=Path(d)/"response"
            def run(args,timeout):
                self.assertIn("--globoff",args);self.assertIn("--disable",args);self.assertIn("--ipv4",args)
                self.assertIn("example.org:443:8.8.8.8",args);self.assertNotIn("-L",args)
                target.write_bytes(b"%PDF-1.4")
                return SimpleNamespace(returncode=0,stdout=b"200\napplication/pdf")
            with patch.object(b.socket,"getaddrinfo",return_value=[(None,None,None,None,("8.8.8.8",443))]):
                self.assertEqual(b.raw("https://example.org/a.pdf","example.org",target,run,1000),"application/pdf")
                calls=[]
                def deny(args,t):
                    calls.append(args)
                    return SimpleNamespace(returncode=92,stdout=b"403\ntext/html")
                with self.assertRaises(b.Refusal):b.raw("https://example.org/a.pdf","example.org",target,deny,1000)
                self.assertEqual(len(calls),1)
            with patch.object(b.socket,"getaddrinfo",return_value=[(None,None,None,None,("10.1.2.3",443))]):
                with self.assertRaises(b.Refusal):b.raw("https://example.org/a.pdf","example.org",target,lambda *a:self.fail("network reached"),1000)

    def test_discovery_and_bounds(self):
        j={"host":"example.org","seen":[],"queue":[],"sitemaps":0}
        r=RobotFileParser();r.parse([])
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"page";f.write_text('<html><a href="/docs/a.pdf">a</a><a href="https://else.org/b.pdf">b</a><a href="/login">login</a><a href="/catalog">catalog</a></html>')
            b.discover(j,{"url":"https://example.org/download","kind":"seed","depth":0},f,"text/html",r)
            self.assertEqual({x["url"] for x in j["queue"]},{"https://example.org/docs/a.pdf","https://example.org/catalog","https://example.org/sitemap.xml"})
            f.write_text('<!DOCTYPE x [<!ENTITY a "x">]><urlset/>')
            with self.assertRaises(b.Refusal):
                b.discover(j,{"url":"https://example.org/sitemap.xml","kind":"sitemap","depth":0},f,"application/xml",r)
            b.enqueue(j,"https://example.org/deep","page",4)
            self.assertNotIn("https://example.org/deep",[x["url"] for x in j["queue"]])

    def test_admin_spool_and_job_controls(self):
        with tempfile.TemporaryDirectory() as d,patch.object(admin,"CONTROL",Path(d)):
            root=Path(d);(root/"requests").mkdir()
            (root/"status.json").write_text(json.dumps({"schema":1,"bulk_jobs":[]}))
            p=SimpleNamespace(CONTROL=root,STATE={},save=lambda:None)
            result=admin.handle({"action":"bulk_create","url":"https://example.org/manuals","brand":"Hikari","mode":"auto","confirmed":True})
            ident=result["id"]
            b.submit(p)
            j=p.STATE["bulk_jobs"][ident]
            self.assertEqual(j["status"],"queued")
            self.assertEqual(j["queue"][0]["kind"],"seed")
            admin.handle({"action":"bulk_pause","id":ident,"confirmed":True});b.submit(p)
            self.assertEqual(j["status"],"paused")
            j["blocked"]=True
            admin.handle({"action":"bulk_resume","id":ident,"confirmed":True});b.submit(p)
            self.assertEqual(j["status"],"paused")
            admin.handle({"action":"bulk_cancel","id":ident,"confirmed":True});b.submit(p)
            self.assertEqual(j["status"],"cancelled")
            self.assertEqual(j["queue"],[])

    def test_typical_catalog_and_cdn_scope(self):
        catalog="https://www.typicalinternational.com/ec/do/xagj/xagj~2000_1000~~1.html?_cid_=FS_20_30"
        pdf="https://img.typicalinternational.com/dwfile/8E/68/16/GC6930A%20intelligent%20sewing%20machine.pdf"
        host="www.typicalinternational.com"
        req=b.request({"action":"bulk_create","url":catalog,"brand":"TYPICAL","mode":"auto","confirmed":True})
        self.assertEqual(req["url"],catalog)
        self.assertEqual(b.url("https://"+host+"/ec/do/xagj/xagj~2010_1000~~1~0000000000000065-1.html?key=&usetype="),"https://"+host+"/ec/do/xagj/xagj~2010_1000~~1~0000000000000065-1.html?key=&usetype=")
        for bad in (catalog+"&token=x",catalog.replace("FS_20_30","https%3A%2F%2F127.0.0.1"),catalog.replace(host,"example.org"),"https://"+host+"/other?_cid_=FS_20_30"):
            with self.assertRaises(ValueError):b.url(bad)
        self.assertEqual(b.item_url(pdf,host,"direct"),pdf)
        for bad,origin,kind in ((pdf,"example.org","direct"),(pdf,host,"page"),(pdf+"?id=1",host,"direct"),(pdf.replace("/dwfile/","/other/"),host,"direct"),(pdf.replace("img.typicalinternational.com","evil.example.org"),host,"direct"),(pdf.replace(".pdf",".html"),host,"direct")):
            with self.assertRaises(ValueError):b.item_url(bad,origin,kind)
        job={"host":host,"seen":[],"queue":[]}
        b.enqueue(job,pdf,"direct",1)
        b.enqueue(job,pdf,"direct",1)
        b.enqueue(job,"https://img.typicalinternational.com/other.pdf","direct",1)
        self.assertEqual([i["url"] for i in job["queue"]],[pdf])

    def test_public_redirect_validation(self):
        host="example.org";seed="https://example.org/catalog";destination="https://example.org/public"
        robot=RobotFileParser();robot.parse(["User-agent: *","Disallow: /private"])
        with tempfile.TemporaryDirectory() as d,patch.object(b.time,"sleep"):
            target=Path(d)/"body"
            calls=[]
            def redirect(value,h,path,run,maximum):
                calls.append(value)
                if value==seed:raise b.Redirect("302","/public")
                return "text/html"
            with patch.object(b,"raw",side_effect=redirect):
                self.assertEqual(b.fetch_public(seed,host,target,None,100,robot),("text/html",destination))
            self.assertEqual(calls,[seed,destination])
            for location in ("/login","/members?rollback_url=/catalog","https://127.0.0.1/x","https://other.org/a","http://example.org/a","/catalog","/public?token=secret"):
                with self.subTest(location=location):
                    with patch.object(b,"raw",side_effect=b.Redirect("302",location)) as raw:
                        with self.assertRaises(b.ItemSkipped):b.fetch_public(seed,host,target,None,100,robot)
                        self.assertEqual(raw.call_count,1)
            with patch.object(b,"raw",side_effect=b.Redirect("302","/private")) as raw:
                with self.assertRaises(b.Refusal):b.fetch_public(seed,host,target,None,100,robot)
                self.assertEqual(raw.call_count,1)
            with patch.object(b,"raw",side_effect=[b.Redirect("302","/public"),b.Refusal("HTTP 403")]) as raw:
                with self.assertRaises(b.Refusal):b.fetch_public(seed,host,target,None,100,robot)
                self.assertEqual(raw.call_count,2)

    def test_resume_only_legacy_redirect(self):
        j={"id":"a"*32,"status":"paused","blocked":True,"error":b.LEGACY_REDIRECT,"queue":[{"url":"https://example.org/catalog","kind":"page"}]}
        self.assertTrue(b.legacy_resume(j))
        for error in ("HTTP 403; access/rate restriction","HTTP 429; access/rate restriction","robots.txt disallows request","HTTP 302 redirect requires validation"):
            self.assertFalse(b.legacy_resume({**j,"error":error}))
        self.assertFalse(b.legacy_resume({**j,"status":"cancelled"}))
        with tempfile.TemporaryDirectory() as d,patch.object(admin,"CONTROL",Path(d)):
            root=Path(d);(root/"requests").mkdir()
            (root/"status.json").write_text(json.dumps({"schema":1,"bulk_jobs":[]}))
            p=SimpleNamespace(CONTROL=root,STATE={"bulk_jobs":{j["id"]:j}},save=lambda:None)
            admin.handle({"action":"bulk_resume","id":j["id"],"confirmed":True})
            b.submit(p)
            self.assertEqual(j["status"],"queued")
            self.assertFalse(j["blocked"])
            self.assertEqual(len(j["queue"]),1)

    def test_v61_structured_document_discovery(self):
        base="https://example.org/catalog"
        parser=b.Links(base)
        parser.feed('<iframe src="/docs/embed.pdf"></iframe><object data="/docs/object.pdf"></object><button data-download-url="/export?id=5">Manual</button><a href="/export?id=6" download>Download</a><a href="/login" download="x.pdf">Login</a>')
        self.assertEqual({(url,kind) for url,kind,_ in parser.links},{("https://example.org/docs/embed.pdf","direct"),("https://example.org/docs/object.pdf","direct"),("https://example.org/export?id=5","direct"),("https://example.org/export?id=6","direct")})
        j={"host":"example.org","seen":[],"queue":[]}
        links=b.json_pdf_links(base,json.dumps({"files":[{"url":"/docs/one.pdf"},{"url":"docs/two.pdf"},{"url":"https://other.org/x.pdf"},{"url":"https://127.0.0.1/a.pdf"},{"url":"/login/a.pdf"}]}).encode())
        for url,kind,name in links:b.enqueue(j,url,kind,1,name)
        self.assertEqual({x["url"] for x in j["queue"]},{"https://example.org/docs/one.pdf","https://example.org/docs/two.pdf"})

    def test_v61_pdf_naming_and_auto_coverage(self):
        import document_pipeline as p
        value="https://img.typicalinternational.com/dwfile/8E/68/16/GC6930A%20intelligent%20sewing%20machine.pdf"
        self.assertEqual(b.document_names(p,{"name":"test.png","model":"xagj~2010_1010~~1~0000000000008701.html"},value),("GC6930A","GC6930A intelligent sewing machine.pdf"))
        j={"mode":"auto","queue":[],"adapters":["httrack","wget"],"adapter_results":[{"tool":"playwright","status":"complete","new_links":0},{"tool":"scrapy","status":"complete","new_links":0}]}
        self.assertTrue(b.intel.defer_mirrors(j))
        self.assertFalse(b.intel.defer_mirrors({**j,"mode":"deep"}))
        self.assertFalse(b.intel.defer_mirrors({**j,"queue":[{"url":value}]}))
        self.assertFalse(b.intel.defer_mirrors({**j,"adapter_results":j["adapter_results"][:1]}))

    def test_v61_filename_source_and_hint_priority(self):
        import document_pipeline as p
        base="https://example.org/docs/"
        for filename,hint,expected in (
            ("file.pdf","service.pdf","service.pdf"),
            ("download.pdf","GC6930A manual.pdf","GC6930A manual.pdf"),
            ("GC6930A%20manual.pdf","test.png","GC6930A manual.pdf"),
            ("GC6930A%20manual.pdf","other.pdf","GC6930A manual.pdf"),
            ("file.pdf","test.png.pdf","file.pdf"),
            ("file.pdf","../outside.pdf","file.pdf"),
            ("export","service.pdf","service.pdf"),
            ("123456.pdf","service.pdf","service.pdf"),
            ("file.pdf","","file.pdf"),
        ):
            with self.subTest(filename=filename,hint=hint):
                self.assertEqual(b.document_names(p,{"name":hint,"model":"MODEL"},base+filename),("MODEL",expected))


    def test_v63_tls_certificate_failure_is_not_a_crawler_retry(self):
        with tempfile.TemporaryDirectory() as d,patch.object(b.time,"sleep"),patch.object(b.socket,"getaddrinfo",return_value=[(None,None,None,None,("8.8.8.8",443))]):
            calls=[]
            def run(args,timeout):
                calls.append(args)
                return SimpleNamespace(returncode=60,stdout=b"000\n\n",stderr=b"SSL certificate problem: unable to get local issuer certificate")
            with self.assertRaises(b.TransportBlocked) as cm:
                b.raw("https://example.org/robots.txt","example.org",Path(d)/"response",run,500000)
            self.assertEqual(len(calls),1)
            self.assertNotIn("-k",calls[0])
            self.assertNotIn("--insecure",calls[0])
            self.assertEqual(cm.exception.diagnostic["code"],"TLS_VERIFY")
            self.assertIn("issuer/chain",str(cm.exception))
            with self.assertRaises(b.TransportRetry):
                b.transport_check(SimpleNamespace(returncode=7),"000","example.org")

    def test_v63_pause_preserves_job_and_secure_recheck(self):
        from contextlib import contextmanager
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"requests").mkdir()
            @contextmanager
            def scratch():
                yield root,None,None
            vault=root/"vault";vault.mkdir(mode=0o700)
            p=SimpleNamespace(CONTROL=root,VAULT=vault,STATE={"bulk_engine":6},save=lambda:None,scratch=scratch)
            req=b.request({"action":"bulk_create","url":"https://example.org/","brand":"ZOJE","mode":"auto","confirmed":True})
            (root/"requests"/("bulk-"+req["id"]+".json")).write_text(json.dumps(req))
            b.submit(p);j=p.STATE["bulk_jobs"][req["id"]]
            original=list(j["adapters"])
            e=b.TransportBlocked("TLS_VERIFY","example.org","TLS verification failed","Correct certificate")
            with patch.object(b,"robots",side_effect=e),patch.object(b,"run_discovery_adapter") as adapter,patch.object(b.intel,"report"):
                self.assertTrue(b.work(p))
                self.assertFalse(b.work(p))
                adapter.assert_not_called()
            self.assertEqual(j["status"],"paused")
            self.assertEqual(j["analysis"]["status"],"blocked")
            self.assertEqual(j["adapters"],original)
            self.assertEqual(len(j["queue"]),1)
            self.assertTrue(b.public(p.STATE)[0]["can_resume"])
            (root/"requests"/("bulk-"+j["id"]+".json")).write_text(json.dumps({"action":"bulk_resume","id":j["id"]}))
            b.submit(p)
            self.assertEqual(j["status"],"queued")
            self.assertNotIn("diagnosis",j)
            with patch.object(b,"robots",side_effect=b.Refusal("robots.txt disallows request")),patch.object(b.intel,"report"):
                self.assertTrue(b.work(p))
            self.assertFalse(b.public(p.STATE)[0]["can_resume"])

    def test_v63_bounded_transient_failure_and_explicit_adapter(self):
        from contextlib import contextmanager
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"requests").mkdir()
            @contextmanager
            def scratch():
                yield root,None,None
            vault=root/"vault";vault.mkdir(mode=0o700)
            p=SimpleNamespace(CONTROL=root,VAULT=vault,STATE={"bulk_engine":6},save=lambda:None,scratch=scratch)
            for mode in ("auto","playwright"):
                req=b.request({"action":"bulk_create","url":"https://example.org/"+mode,"brand":"ZOJE","mode":mode,"confirmed":True})
                (root/"requests"/("bulk-"+req["id"]+".json")).write_text(json.dumps(req))
                b.submit(p);j=p.STATE["bulk_jobs"][req["id"]]
                e=b.TransportRetry("CONNECT","example.org","Connection failed","Check origin")
                with patch.object(b,"robots",side_effect=e),patch.object(b.intel,"report"):
                    for _ in range(3 if mode=="auto" else 1):
                        j["due"]=0
                        self.assertTrue(b.work(p))
                self.assertEqual(j["status"],"paused")
                self.assertEqual(j["diagnosis"]["code"],"CONNECT")
                self.assertFalse(b.work(p))
                self.assertTrue(b.diagnostic_resume(j))
                if mode=="auto":self.assertEqual(j["queue"][0]["tries"],3)
