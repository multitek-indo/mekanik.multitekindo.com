#!/usr/bin/env python3
"""Research-only direct vendor baseline using existing bulk-download safety primitives."""
import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit, unquote
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import bulk_download as bulk

SEEDS={"SUPUMOTOR":"https://www1.supumotor.com/",
       "FENGGUANJIA":"https://www.fengguanjia.cn/"}
MAX_PAGES=4
PAGE_LIMIT=2_000_000
RELEVANT=re.compile(r"manual|download|catalog|product|support|document|resource|parts|service|说明书|下载|资料|产品",re.I)

def bounded_run(args, timeout):
    return subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=min(timeout,100),check=False)

def scoped(value,host):
    try:
        u=urlsplit(value)
        if u.query or u.fragment or bulk.auth_target(value):
            return None
        value=bulk.url(value,host)
        if re.search(r"(?:^|[/_.-])(private|restricted|firmware|eeprom|software)(?:$|[/_.-])",unquote(u.path),re.I):
            return None
        return value
    except (ValueError,TypeError):
        return None

def extract(value, body, ctype):
    if ctype in ("application/xml","text/xml") or urlsplit(value).path.lower().endswith(".xml"):
        if re.search(rb"<!DOCTYPE|<!ENTITY",body,re.I):
            raise ValueError("unsafe XML")
        root=ET.fromstring(body)
        typ=root.tag.split("}")[-1]
        if typ not in ("urlset","sitemapindex"):
            raise ValueError("not sitemap")
        return [(x.text.strip(),"sitemap" if typ=="sitemapindex" else
                 "direct" if bulk.pdf_path(x.text.strip()) else "page","")
                for x in root.iter() if x.tag.split("}")[-1]=="loc" and x.text][:500]
    if ctype in ("text/html","application/xhtml+xml"):
        parser=bulk.Links(value)
        parser.feed(body.decode("utf-8",errors="replace"))
        return parser.links
    if ctype=="application/json" or ctype.endswith("+json"):
        return bulk.json_pdf_links(value,body)
    return []

def plan(links,host,observed_on):
    candidates={}
    pages={}
    for value,kind,_ in links:
        v=scoped(value,host)
        if not v:
            continue
        if kind=="direct" or bulk.pdf_path(v):
            candidates[v]={"url":v,"observed_on":observed_on,"outcome":"pending"}
        elif kind=="sitemap" or RELEVANT.search(unquote(urlsplit(v).path)):
            pages[v]=kind
    return list(candidates.values()),sorted(pages,key=lambda v:(pages[v]!="sitemap",v))

def baseline(vendor,fetch=None,robot_factory=None):
    seed=SEEDS[vendor]
    host=urlsplit(seed).hostname
    report={"vendor":vendor,"seed":seed,"pages":[],"candidates":[],
            "verified_pdf_count":None,"production_job_created":False,
            "status":"INCOMPLETE","scope":"same-host observed public links only"}
    start=time.monotonic()
    with tempfile.TemporaryDirectory(prefix="mtk-vendor-") as tmp:
        folder=Path(tmp)
        try:
            robot=(robot_factory or (lambda:bulk.robots({"host":host},folder,bounded_run)))()
        except (ValueError,OSError,subprocess.TimeoutExpired) as exc:
            report.update(status="ROBOTS_UNAVAILABLE_OR_RESTRICTED",error_type=type(exc).__name__)
            return report
        pending=[seed]
        for sm in robot.site_maps() or []:
            v=scoped(sm,host)
            if v and not bulk.pdf_path(v) and v not in pending:
                pending.append(v)
        seen=set()
        results={}
        while pending and len(report["pages"])<MAX_PAGES and time.monotonic()-start<240:
            value=pending.pop(0)
            if value in seen:
                continue
            seen.add(value)
            try:
                if not robot.can_fetch(bulk.UA,value):
                    raise bulk.Refusal("robots disallows request")
                if fetch is None:
                    dst=folder/"page"
                    ctype,final=bulk.fetch_public(value,host,dst,bounded_run,PAGE_LIMIT,robot)
                    body=dst.read_bytes()
                else:
                    ctype,final,body=fetch(value)
                links=extract(final,body,ctype)
                candidates,pages=plan(links,host,final)
                for candidate in candidates:
                    results.setdefault(candidate["url"],candidate)
                report["pages"].append({"url":value,"status":"FETCHED",
                    "content_type":ctype,"observed_links":len(links),"pdf_candidates":len(candidates)})
                for v in pages:
                    if v not in seen and v not in pending and len(pending)<100:
                        pending.append(v)
            except (ValueError,OSError,ET.ParseError,subprocess.TimeoutExpired) as exc:
                report["pages"].append({"url":value,"status":"STOPPED","error_type":type(exc).__name__})
                report["status"]="BLOCKED_OR_INCOMPLETE"
                break
        else:
            report["status"]="BOUNDED_SAMPLE_COMPLETE"
        report["candidates"]=list(results.values())[:500]
        report["remaining_observed_pages"]=len(pending)
    report["elapsed_seconds"]=round(time.monotonic()-start,3)
    return report

class SelfTest(unittest.TestCase):
    def test_same_host_only(self):
        c,p=plan([("https://www1.supumotor.com/manual.pdf","direct",""),
                  ("https://elsewhere.org/manual.pdf","direct",""),
                  ("https://www1.supumotor.com/login.html","page",""),
                  ("https://www1.supumotor.com/product/index.html","page","")],
                 "www1.supumotor.com",SEEDS["SUPUMOTOR"])
        self.assertEqual(len(c),1)
        self.assertEqual(len(p),1)
    def test_no_pdf_download(self):
        from urllib.robotparser import RobotFileParser
        r=RobotFileParser();r.parse([])
        calls=[]
        def mock(v):
            calls.append(v)
            return "text/html",v,b'<html><a href="/manual.pdf">manual</a></html>'
        result=baseline("SUPUMOTOR",mock,lambda:r)
        self.assertEqual(calls,[SEEDS["SUPUMOTOR"]])
        self.assertEqual(len(result["candidates"]),1)
        self.assertIsNone(result["verified_pdf_count"])
    def test_robots_block(self):
        from urllib.robotparser import RobotFileParser
        r=RobotFileParser();r.parse(["User-agent: *","Disallow: /"])
        result=baseline("SUPUMOTOR",lambda _:self.fail("unexpected fetch"),lambda:r)
        self.assertEqual(result["status"],"BLOCKED_OR_INCOMPLETE")
    def test_xml_entity_rejected(self):
        with self.assertRaises(ValueError):
            extract("https://example.org/sitemap.xml",b'<!DOCTYPE foo><urlset/>',"application/xml")
    def test_login_redirect_stops(self):
        from urllib.robotparser import RobotFileParser
        r=RobotFileParser();r.parse([])
        def mock(v):
            raise bulk.ItemSkipped("Redirect to login/account; not followed")
        self.assertEqual(baseline("FENGGUANJIA",mock,lambda:r)["status"],"BLOCKED_OR_INCOMPLETE")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--live",action="store_true")
    p.add_argument("--vendor",choices=tuple(SEEDS))
    a=p.parse_args()
    if a.self_test:
        unittest.main(argv=["vendor_baseline"],verbosity=2)
    elif a.live and a.vendor:
        print(json.dumps(baseline(a.vendor),ensure_ascii=False,indent=2),flush=True)
    else:
        p.error("use --self-test or --live --vendor")
if __name__=="__main__":
    main()
