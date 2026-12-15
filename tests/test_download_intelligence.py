import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import bulk_download as bulk
import download_intelligence as intel

def job():
    return {"id":"a"*32,"host":"example.org","url":"https://example.org/catalog","mode":"auto","status":"queued","pages":1,"imported":0,"duplicate":0,"seen":["https://example.org/catalog"],"queue":[{"url":"https://example.org/news","kind":"page","depth":1}],"adapters":list(bulk.DISCOVERY)}

class IntelligenceTests(unittest.TestCase):
    def test_migration_and_dynamic_selection(self):
        p=SimpleNamespace(STATE={"bulk_engine":6});j=job()
        original=list(j["queue"])
        self.assertTrue(intel.prepare(p,j))
        self.assertEqual(j["queue"],original)
        self.assertEqual(j["report_start_seen"],1)
        self.assertFalse(intel.early(p,j))
        parser=bulk.Links(j["url"]);html="<html><script>fetch('/public.json')</script></html>";parser.feed(html)
        intel.observe(j,parser,html,2.5)
        self.assertTrue(intel.early(p,j))
        self.assertEqual(j["adapters"][0],"playwright")
        self.assertFalse(intel.early(p,j))
        self.assertEqual(j["analysis"]["seconds"],2.5)
        self.assertEqual(j["queue"],original)
        self.assertTrue(intel.prepare(p,j))
        self.assertTrue(j["early_probe_done"])

    def test_history_is_preference_not_permission(self):
        p=SimpleNamespace(STATE={"bulk_engine":6});j=job();intel.prepare(p,j)
        intel.learn(p,j,"wget",True);intel.learn(p,j,"scrapy",False)
        intel.pick(p,j)
        self.assertEqual(j["adapters"][0],"wget")
        j["mode"]="httrack";j["adapters"]=["httrack"];intel.pick(p,j)
        self.assertEqual(j["adapters"],["httrack"])
        j["mode"]="auto";j["adapters"]=list(bulk.DISCOVERY)
        p.STATE["bulk_knowledge"][j["host"]]["methods"]["wget"]["updated"]=time.time()-31*86400
        intel.pick(p,j)
        self.assertEqual(j["adapters"][0],"httrack")

    def test_priority_and_batch(self):
        items=[{"url":"https://example.org/"+path,"kind":kind,"depth":1} for path,kind in [("news","page"),("product","page"),("manual.pdf","direct"),("sitemap.xml","sitemap")]]
        self.assertEqual([x["kind"] for x in sorted(items,key=intel.priority)],["direct","sitemap","page","page"])
        self.assertTrue(sorted(items,key=intel.priority)[2]["url"].endswith("product"))
        p=SimpleNamespace(STATE={});calls=[]
        def work(current):calls.append("work");return True
        def submit(current):calls.append("submit")
        self.assertEqual(intel.batch(p,work,submit,limit=3,seconds=100),3)
        self.assertEqual(calls,["work","submit","work","submit","work"])
        with patch.object(intel.time,"monotonic",side_effect=[0,46]):
            self.assertEqual(intel.batch(p,work,submit,limit=8,seconds=45),1)

    def test_scoped_profile(self):
        config={"example.org":{"catalog_prefixes":["/catalog/"],"query_keys":["catalog_code"],"pdf_assets":{"cdn.example.org":["/pdf/"]}}}
        with patch.object(intel,"profiles",return_value=config):
            self.assertEqual(bulk.url("https://example.org/catalog/list?catalog_code=ABC"),"https://example.org/catalog/list?catalog_code=ABC")
            for u in ("https://example.org/other?catalog_code=ABC","https://other.org/catalog/list?catalog_code=ABC","https://example.org/catalog/list?catalog_code=https%3A%2F%2F127.0.0.1","https://example.org/catalog/list?token=x"):
                with self.assertRaises(ValueError):bulk.url(u)
            self.assertEqual(bulk.item_url("https://cdn.example.org/pdf/a.pdf","example.org","direct"),"https://cdn.example.org/pdf/a.pdf")
            for u in ("https://cdn.example.org/other/a.pdf","https://cdn.example.org/pdf/a.html","https://cdn.example.org/pdf/a.pdf?id=1","https://127.0.0.1/pdf/a.pdf"):
                with self.assertRaises(ValueError):bulk.item_url(u,"example.org","direct")
        # The profile's preference never changes host/robots/auth rules.

    def test_pressure_reduces_batch_and_defers_recovery(self):
        p=SimpleNamespace(STATE={"bulk_jobs":{"a":{"status":"queued","due":0}},"recovery_due":time.time()+100})
        with patch.object(intel,"resource_budget",return_value=(0,"RAM")),patch.object(bulk,"work") as work:
            self.assertEqual(bulk.work_batch(p),0);work.assert_not_called()
        with patch.object(intel,"resource_budget",return_value=(2,"OCR")),patch.object(bulk,"work",return_value=True) as work,patch.object(bulk,"submit"):
            self.assertEqual(bulk.work_batch(p),2);self.assertEqual(work.call_count,2)
        p.STATE["recovery_due"]=0
        with patch.object(intel,"resource_budget",return_value=(8,"Normal")),patch.object(bulk,"work") as work:
            self.assertEqual(bulk.work_batch(p),0);work.assert_not_called()

    def test_batch_robots_cache_scoped(self):
        with tempfile.TemporaryDirectory() as d,patch.object(bulk,"_ROBOTS_CACHE",{}):
            def raw(value,host,target,run,maximum):
                target.write_text("User-agent: *\nDisallow: /private");return "text/plain"
            with patch.object(bulk,"raw",side_effect=raw) as call:
                j={"host":"example.org"}
                r=bulk.robots(j,Path(d),None)
                self.assertFalse(r.can_fetch(bulk.UA,"https://example.org/private"))
                self.assertIs(r,bulk.robots(j,Path(d),None))
                self.assertEqual(call.call_count,1)
                bulk.robots(j,Path(d),None,host="cdn.example.org")
                self.assertEqual(call.call_count,2)

    def test_download_routes_before_products(self):
        paths=["Home/Product/123","Home/Info/22","Home/News","Home/DownloadInfo/73","Home/Download/001001"]
        items=[{"url":"https://example.org/"+path,"kind":"page","depth":1} for path in paths]
        ordered=[x["url"].split("example.org/")[1] for x in sorted(items,key=intel.priority)]
        self.assertEqual(ordered,["Home/DownloadInfo/73","Home/Download/001001","Home/Product/123","Home/Info/22","Home/News"])

    def test_explicit_pdf_literals_only(self):
        parser=bulk.Links("https://example.org/catalog")
        parser.feed("""<script>let a='/docs/one.pdf';let b='/docs/'+id+'.pdf';let c='https://example.org/login/a.pdf';</script><button onclick="open('/docs/two.pdf')">Download</button><p>'/docs/no.pdf'</p>""")
        self.assertEqual({v for v,k,_ in parser.links if k=="direct"},
                         {"https://example.org/docs/one.pdf","https://example.org/docs/two.pdf"})

    def test_robots_same_host_redirect_and_html_hold(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);j={"host":"example.org"}
            calls=[]
            def raw(value,host,target,run,maximum):
                calls.append(value)
                if value.endswith("/robots.txt"):raise bulk.Redirect("301","/robots-policy.txt")
                target.write_text("User-agent: *\nDisallow: /private\n");return "text/plain"
            with patch.object(bulk,"raw",side_effect=raw):
                r=bulk.robots(j,folder,None)
                self.assertFalse(r.can_fetch(bulk.UA,"https://example.org/private"))
                self.assertEqual(len(calls),2)
            def homepage(value,host,target,run,maximum):
                if value.endswith("/robots.txt"):raise bulk.Redirect("301","/")
                target.write_text("<html>homepage</html>");return "text/html"
            with patch.object(bulk,"raw",side_effect=homepage):
                with self.assertRaisesRegex(bulk.Refusal,"returned HTML"):bulk.robots(j,folder,None)
            for dest in ("http://example.org/robots.txt","https://other.org/robots.txt","/login"):
                with patch.object(bulk,"raw",side_effect=bulk.Redirect("301",dest)) as call:
                    with self.assertRaisesRegex(bulk.Refusal,"outside public policy scope"):bulk.robots(j,folder,None)
                    self.assertEqual(call.call_count,1)
            def malformed(value,host,target,run,maximum):
                target.write_text("not a robots policy");return "text/plain"
            with patch.object(bulk,"raw",side_effect=malformed):
                with self.assertRaisesRegex(bulk.Refusal,"missing policy directives"):bulk.robots(j,folder,None)
