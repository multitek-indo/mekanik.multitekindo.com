import copy
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import bulk_download as b
import download_adapters as adapters
import download_intelligence as intel

class WebsiteIntelligenceTests(unittest.TestCase):
    def test_historical_diagnosis_without_state_mutation_or_resume(self):
        base={"id":"a"*32,"host":"example.org","url":"https://example.org/","status":"complete_with_errors","pages":0,"files":0,"review":0,"queue":[]}
        cases=[
            ({**base,"error":"HTTP 000 / curl 60"},"TLS_VERIFY"),
            ({**base,"pages":1,"error":"HTTP 000 / curl 28","adapter_results":[{"detail":"HTTP 000 / curl 56"},{"detail":"HTTP 567 / curl 0"}]},"NETWORK_HISTORY"),
            ({**base,"status":"paused","blocked":True,"error":"robots.txt disallows request","queue":[{}]},"ROBOTS_POLICY"),
            ({**base,"pages":95,"files":1,"review":1},"PDF_REVIEW"),
            ({**base,"status":"no_pdf"},"NO_VERIFIED_DISCOVERY"),
            ({**base,"status":"limit"},"DISCOVERY_LIMIT"),
            ({**base,"status":"paused","blocked":True,"error":"HTTP 403; access/rate restriction"},"ACCESS_POLICY"),
        ]
        for j,code in cases:
            with self.subTest(code=code):
                before=copy.deepcopy(j)
                r=b.public({"bulk_jobs":{"a":j}})[0]
                self.assertEqual(r["diagnosis"]["code"],code)
                self.assertEqual(r["diagnosis"]["source"],"recorded_evidence")
                self.assertFalse(r["can_resume"])
                self.assertEqual(j,before)
        self.assertIsNone(b.inferred_diagnosis({**base,"status":"running","error":"HTTP 000 / curl 60"}))

    def test_actual_transport_diagnosis_keeps_secure_recheck(self):
        j={"status":"paused","blocked":True,"queue":[{}],"diagnosis":{"code":"TLS_VERIFY","recheck":True,"cause":"TLS"}}
        row=b.public({"bulk_jobs":{"a":j}})[0]
        self.assertTrue(row["can_resume"])
        self.assertEqual(row["diagnosis"],j["diagnosis"])

    def test_false_success_and_partial(self):
        for rc,error,links,expected in [(0,None,[],"complete"),(0,"Retry",[],"failed"),(0,"Retry",["pdf"],"partial"),(1,None,[],"failed"),(1,None,["pdf"],"partial")]:
            self.assertEqual(adapters.discovery_status(rc,error,links),expected)

    def test_empty_script_is_rendering_hypothesis(self):
        j={"host":"example.org","url":"https://example.org/","mode":"auto","status":"queued","pages":1,"imported":0,"duplicate":0,"queue":[],"seen":[],"adapters":list(b.DISCOVERY)}
        p=SimpleNamespace(STATE={"bulk_engine":6})
        intel.prepare(p,j)
        parser=b.Links(j["url"]);html="<html><script src='/app.js'></script></html>";parser.feed(html)
        intel.observe(j,parser,html,1)
        self.assertFalse(j["analysis"]["dynamic_hint"])
        self.assertTrue(intel.early(p,j))
        self.assertEqual(j["adapters"][0],"playwright")

    def test_external_candidates_are_observed_not_queued(self):
        j={"host":"example.org","queue":[],"seen":[]}
        parser=b.Links("https://example.org/catalog")
        parser.feed('<a href="https://vendor.example.net/manual/a.pdf">manual</a>'
                    '<a href="https://vendor.example.net/support/">support</a>'
                    '<a href="https://example.org/own.pdf">own</a>'
                    '<a href="https://vendor.example.net/login/manual.pdf">login</a>'
                    '<a href="https://vendor.example.net/manual/?token=x">token</a>'
                    '<a href="https://127.0.0.1/manual.pdf">private</a>'
                    '<a href="https://vendor.example.net/news/">news</a>')
        b.record_source_candidates(j,parser);b.record_source_candidates(j,parser)
        self.assertEqual([x["url"] for x in j["source_candidates"]],["https://vendor.example.net/manual/a.pdf","https://vendor.example.net/support/"])
        self.assertTrue(all(x["validation"]=="unverified_external_link" for x in j["source_candidates"]))
        self.assertEqual(j["queue"],[])
