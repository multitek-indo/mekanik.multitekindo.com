#!/usr/bin/env python3
"""Isolated TOSBOT-compatible text reasoning check. No search or vendor downloads."""
import argparse
import json
import re
import sys
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler

DEFAULTS = {
    "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-3.1-flash-lite"),
}
FIELDS = {"AI_PRIMARY", "AI_TIMEOUT"} | {
    p.upper() + "_" + s for p in DEFAULTS for s in ("API_KEY", "MODEL", "BASE_URL")
}
CONFIG = Path("/etc/tosbot-ai/tosbot.env")

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def parse_config(text):
    """Read simple KEY=value syntax as data, never source a shell file."""
    cfg = {}
    for line in text.splitlines():
        m = re.match(r"^\s*([A-Za-z_][A-Za-z_0-9]*)\s*=\s*(.*?)\s*$", line)
        if not m or m[1] not in FIELDS:
            continue
        k, v = m.groups()
        if k in cfg:
            raise ValueError("duplicate provider configuration field")
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
            v = v[1:-1]
        if any(ord(c) < 32 or ord(c) == 127 for c in v):
            raise ValueError("invalid provider field")
        cfg[k] = v
    if cfg.get("AI_PRIMARY", "groq").lower() != "groq":
        raise ValueError("unsupported primary provider")
    return cfg

def settings(cfg, provider):
    prefix = provider.upper() + "_"
    default_base, default_model = DEFAULTS[provider]
    base = cfg.get(prefix+"BASE_URL", default_base).rstrip("/")
    model = cfg.get(prefix+"MODEL", default_model)
    secret = cfg.get(prefix+"API_KEY", "")
    if base != default_base:
        raise ValueError("nonstandard endpoint; review manually")
    if not re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", model):
        raise ValueError("invalid model ID")
    timeout = max(8, min(120, int(cfg.get("AI_TIMEOUT", "40"))))
    return base, model, secret, timeout

def payload(provider, model, subject):
    messages = [
        {"role":"system","content":"Generate two public web search queries for sewing machine manuals, preferably using relevant Chinese and English terms. Return only a JSON object with a queries array of two distinct strings. Do not generate URLs, use login-only sources or guess numeric filenames."},
        {"role":"user","content":json.dumps({"vendor":subject}, ensure_ascii=False)}
    ]
    data = {"model":model, "messages":messages}
    if provider == "groq":
        data["max_completion_tokens"] = 500
        if model in ("openai/gpt-oss-120b","openai/gpt-oss-20b"):
            data.update(reasoning_effort="low",include_reasoning=False)
    else:
        data["max_tokens"] = 500
    return data

def call_api(base, secret, data, timeout):
    if base not in {v[0] for v in DEFAULTS.values()}:
        raise ValueError("unapproved endpoint")
    request = Request(base+"/chat/completions", data=json.dumps(data).encode(),
                      headers={"Authorization":"Bearer "+secret,
                               "Content-Type":"application/json", "Accept":"application/json"})
    opener = build_opener(ProxyHandler({}), NoRedirect())
    with opener.open(request, timeout=timeout) as res:
        body = res.read(1024*1024+1)
    if len(body)>1024*1024:
        raise ValueError("response exceeds budget")
    return json.loads(body)

def parse_queries(response):
    content = response["choices"][0]["message"]["content"].strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.I)
    queries = json.loads(content)["queries"]
    if (not isinstance(queries,list) or len(queries)!=2
            or any(not isinstance(q,str) or not 1<=len(q.strip())<=300
                   or re.search(r"[\x00-\x1f\x7f]",q) for q in queries)
            or len({q.strip() for q in queries})!=2):
        raise ValueError("invalid structured queries")
    return queries

def check(cfg, provider, subject, call=call_api):
    base, model, secret, timeout = settings(cfg, provider)
    row={"provider":provider, "model":model, "endpoint":base,
         "timeout_seconds":timeout, "search_performed":False}
    if not secret or secret.startswith("ISI_"):
        return dict(row,status="SKIPPED_NO_KEY")
    started=time.monotonic()
    try:
        response=call(base,secret,payload(provider,model,subject),timeout)
        queries=parse_queries(response)
        # Do not persist arbitrary model output; query contents are advisory and
        # could contain sensitive text. Record validation count and token totals only.
        usage=response.get("usage",{})
        row.update(status="PASS",query_count=len(queries),
                   usage={k:v for k,v in usage.items()
                          if k in ("prompt_tokens","completion_tokens","total_tokens") and type(v) is int})
    except HTTPError as exc:
        row.update(status="HTTP_ERROR",http_status=exc.code)
        retry=exc.headers.get("Retry-After","") if exc.headers else ""
        if retry.isdigit():
            row["retry_after_seconds"]=int(retry)
        # No retry and no raw response body.
        exc.close()
    except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError) as exc:
        row.update(status="ERROR",error_type=type(exc).__name__)
    row["elapsed_seconds"]=round(time.monotonic()-started,3)
    return row

class SelfTest(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(settings({}, "gemini")[1],"gemini-3.1-flash-lite")
        self.assertEqual(settings({}, "groq")[1],"openai/gpt-oss-120b")
    def test_actual_override(self):
        cfg=parse_config('GEMINI_MODEL="custom-model"\nAI_TIMEOUT=25\nOTHER_SECRET=ignore\n')
        self.assertEqual(settings(cfg,"gemini")[1::2],("custom-model",25))
        self.assertNotIn("OTHER_SECRET",cfg)
    def test_reject_endpoint(self):
        with self.assertRaises(ValueError):
            settings({"GROQ_BASE_URL":"https://api.groq.com/openai/v1/other"},"groq")
    def test_duplicate(self):
        with self.assertRaises(ValueError):
            parse_config("GROQ_MODEL=a\nGROQ_MODEL=b")
    def test_payload(self):
        p=payload("groq","openai/gpt-oss-120b","FENGGUANJIA")
        self.assertEqual(p["reasoning_effort"],"low")
        self.assertFalse(p["include_reasoning"])
        self.assertNotIn("tools",payload("gemini","gemini-3.1-flash-lite","SUPU"))
    def test_no_key(self):
        self.assertEqual(check({},"groq","test")["status"],"SKIPPED_NO_KEY")
    def test_valid(self):
        def mock(*args):
            return {"choices":[{"message":{"content":'{"queries":["alpha","beta"]}'}}],
                    "usage":{"total_tokens":12}}
        row=check({"GEMINI_API_KEY":"fixture"},"gemini","test",mock)
        self.assertEqual(row["status"],"PASS")
        self.assertFalse(row["search_performed"])
        self.assertNotIn("fixture",json.dumps(row))
    def test_429(self):
        def mock(*args):
            raise HTTPError("https://example.org",429,"quota",{"Retry-After":"60"},None)
        row=check({"GROQ_API_KEY":"fixture"},"groq","test",mock)
        self.assertEqual(row["http_status"],429)
        self.assertEqual(row["retry_after_seconds"],60)
    def test_bad_output(self):
        def mock(*args):
            return {"choices":[{"message":{"content":'{"queries":["a","a"]}'}}]}
        self.assertEqual(check({"GROQ_API_KEY":"fixture"},"groq","test",mock)["status"],"ERROR")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test",action="store_true")
    parser.add_argument("--live",action="store_true")
    parser.add_argument("--config",type=Path,default=CONFIG)
    parser.add_argument("--provider",choices=("groq","gemini","both"),default="both")
    parser.add_argument("--subject",default="FENGGUANJIA")
    args=parser.parse_args()
    if args.self_test:
        unittest.main(argv=["tosbot_provider_check"],verbosity=2)
    elif args.live:
        try:
            cfg=parse_config(args.config.read_text(encoding="utf-8"))
            providers=tuple(DEFAULTS) if args.provider=="both" else (args.provider,)
            # Prevalidate all settings before any provider request.
            for provider in providers:
                settings(cfg,provider)
            for provider in providers:
                print("Testing "+provider.upper()+"...",file=sys.stderr,flush=True)
                print(json.dumps(check(cfg,provider,args.subject)),flush=True)
        except (OSError,ValueError,UnicodeError):
            sys.exit("Provider config unavailable or invalid; no raw configuration printed")
    else:
        parser.error("use --self-test or --live; live uses authorized TOSBOT provider quota")

if __name__=="__main__":
    main()
