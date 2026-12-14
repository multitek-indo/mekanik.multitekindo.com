#!/usr/bin/env python3
"""Research-only matched fixed vs Gemini query discovery. No vendor fetch or publication."""
import argparse
import json
import os
import re
import sys
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, ProxyHandler
import discovery_probe as discovery
import tosbot_provider_check as tosbot

def local_search(query, port):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("invalid loopback port")
    url = "http://127.0.0.1:" + str(port) + "/search?" + urlencode({
        "q": query, "format": "json", "categories": "general"})
    opener = build_opener(ProxyHandler({}), tosbot.NoRedirect())
    req = Request(url, headers={"Accept": "application/json"})
    with opener.open(req, timeout=40) as res:
        raw = res.read(2*1024*1024+1)
    if len(raw) > 2*1024*1024:
        raise ValueError("search response exceeds budget")
    data = json.loads(raw)
    if not isinstance(data.get("results"), list):
        raise ValueError("invalid search response")
    issues = data.get("unresponsive_engines", [])
    if not isinstance(issues, list):
        raise ValueError("invalid upstream status")
    return [r.get("url") for r in data["results"][:10]], len(issues)

def text_queries(cfg, subject):
    base, model, secret, timeout = tosbot.settings(cfg, "gemini")
    if not secret or secret.startswith("ISI_"):
        raise ValueError("Gemini key missing")
    started = time.monotonic()
    response = tosbot.call_api(base, secret, tosbot.payload("gemini",model,subject), timeout)
    queries = tosbot.parse_queries(response)
    usage = response.get("usage", {})
    return queries, {
        "model": model,
        "usage": {k:v for k,v in usage.items() if k in
                  ("prompt_tokens","completion_tokens","total_tokens") and type(v) is int},
        "elapsed_seconds": round(time.monotonic()-started,3)
    }

def query_pair(queries):
    if (not isinstance(queries,list) or len(queries)!=2 or
        any(not isinstance(q,str) or not 1<=len(q.strip())<=300 or
            re.search(r"[\x00-\x1f\x7f]",q) for q in queries) or
        len({q.strip() for q in queries})!=2):
        raise ValueError("two distinct bounded queries required")
    return queries

def run_arm(queries, search, pause):
    started = time.monotonic()
    rows, urls = [], []
    stopped = False
    for i, query in enumerate(query_pair(queries)):
        if stopped:
            rows.append({"query":query,"status":"SKIPPED_POLICY_OR_QUOTA"})
            continue
        if i:
            pause(3)
        try:
            found, issues = search(query)
            candidates = discovery.candidate_urls(found[:10])
            urls.extend(c["url"] for c in candidates)
            rows.append({"query":query,"status":"PARTIAL" if issues else "COMPLETE",
                         "candidate_count":len(candidates),"upstream_issues":issues,
                         "candidates":candidates})
        except HTTPError as exc:
            rows.append({"query":query,"status":"HTTP_ERROR","http_status":exc.code})
            stopped = exc.code in (401,403,429)
            exc.close()
        except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
            rows.append({"query":query,"status":"ERROR","error_type":type(exc).__name__})
    return {"queries":rows,"candidates":discovery.candidate_urls(urls),
            "all_queries_complete":all(r["status"]=="COMPLETE" for r in rows),
            "blocked":stopped,
            "elapsed_seconds":round(time.monotonic()-started,3)}

def compare(cfg, subject, fixed, search, generate=text_queries, pause=time.sleep):
    fixed=query_pair(fixed)
    generated,meta=generate(cfg,subject)
    generated=query_pair(generated)
    fixed_result=run_arm(fixed,search,pause)
    if fixed_result["blocked"]:
        ai_result={"queries":[{"query":q,"status":"SKIPPED_POLICY_OR_QUOTA"} for q in generated],
                   "candidates":[],"all_queries_complete":False,"blocked":True,"elapsed_seconds":0}
    else:
        pause(3)
        ai_result=run_arm(generated,search,pause)
    return {"subject":subject,"fixed":fixed_result,"gemini":ai_result,
            "reasoning":meta,"candidate_review_required":True,
            "verified_pdf_count":None,
            "note":"Candidate discovery only. No vendor fetch, rights check or PDF health validation."}

class SelfTest(unittest.TestCase):
    def test_matched_budget(self):
        calls=[]
        def search(q):
            calls.append(q)
            return ["https://example.org/a.pdf"],0
        r=compare({},"test",["one","two"],search,
                  lambda *_:(["alpha","beta"],{"usage":{"total_tokens":99}}),
                  lambda _:None)
        self.assertEqual(calls,["one","two","alpha","beta"])
        self.assertEqual(len(r["fixed"]["candidates"]),1)
        self.assertEqual(len(r["gemini"]["candidates"]),1)
        self.assertTrue(r["fixed"]["all_queries_complete"])
        self.assertIsNone(r["verified_pdf_count"])
    def test_partial_upstream(self):
        r=run_arm(["one","two"],lambda q:([],2),lambda _:None)
        self.assertFalse(r["all_queries_complete"])
        self.assertEqual(r["queries"][0]["status"],"PARTIAL")
    def test_http_error_not_zero_yield(self):
        def search(q):
            raise HTTPError("https://example.org",429,"quota",{},None)
        r=run_arm(["one","two"],search,lambda _:None)
        self.assertFalse(r["all_queries_complete"])
        self.assertEqual(r["queries"][0]["http_status"],429)
        self.assertEqual(r["queries"][1]["status"],"SKIPPED_POLICY_OR_QUOTA")
        calls=[]
        def blocked(q):
            calls.append(q)
            raise HTTPError("https://example.org",403,"denied",{},None)
        r=compare({},"test",["one","two"],blocked,
                  lambda *_:(["alpha","beta"],{}),lambda _:None)
        self.assertEqual(calls,["one"])
        self.assertFalse(r["gemini"]["all_queries_complete"])
    def test_invalid_queries(self):
        with self.assertRaises(ValueError):
            query_pair(["same","same"])
    def test_invalid_port(self):
        with self.assertRaises(ValueError):
            local_search("test",0)
    def test_candidate_limit(self):
        r=run_arm(["one","two"],lambda q:(
            ["https://example.org/"+str(i) for i in range(20)],0),lambda _:None)
        self.assertEqual(len(r["candidates"]),10)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--live",action="store_true")
    p.add_argument("--config",type=Path,default=tosbot.CONFIG)
    p.add_argument("--backend",choices=("brave","searxng"))
    p.add_argument("--port",type=int,default=8888)
    p.add_argument("--subject")
    p.add_argument("--query",action="append",default=[])
    args=p.parse_args()
    if args.self_test:
        unittest.main(argv=["matched_search"],verbosity=2)
        return
    if not args.live or not args.backend or not args.subject:
        p.error("use --self-test or explicit --live with backend, subject and two queries")
    try:
        query_pair(args.query)
        if args.backend=="brave":
            if not os.environ.get("BRAVE_SEARCH_API_KEY"):
                raise ValueError("Brave API key missing")
            search=lambda q:(discovery.brave(q),0)
        else:
            if not 1<=args.port<=65535:
                raise ValueError("invalid port")
            search=lambda q:local_search(q,args.port)
        cfg=tosbot.parse_config(args.config.read_text(encoding="utf-8"))
        print("Running bounded matched benchmark...",file=sys.stderr,flush=True)
        result=compare(cfg,args.subject,args.query,search)
        result["backend"]=args.backend
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except HTTPError as exc:
        code=exc.code
        exc.close()
        sys.exit("Provider HTTP error "+str(code))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError) as exc:
        sys.exit("Benchmark failed: "+type(exc).__name__+"; no provider body or key printed")

if __name__=="__main__":
    main()
