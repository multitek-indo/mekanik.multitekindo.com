#!/usr/bin/env python3
"""Opt-in provider pilot; candidates only. No vendor fetch or production access."""
import argparse
import json
import os
import re
import sys
import time
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler

MAX_RESPONSE = 2 * 1024 * 1024
BRAVE = "https://api.search.brave.com/res/v1/web/search"
GROQ = "https://api.groq.com/openai/v1/chat/completions"
GEMINI = "https://generativelanguage.googleapis.com/v1beta/models/"

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def api(url, headers, payload=None):
    # Fixed provider endpoints only; do not relay credentials across redirects.
    if not (url.startswith(BRAVE + "?") or url == GROQ
            or re.fullmatch(re.escape(GEMINI) + r"[A-Za-z0-9._-]+:generateContent", url)):
        raise ValueError("unapproved provider endpoint")
    data = json.dumps(payload).encode() if payload is not None else None
    req = Request(url, data=data, headers={"Accept": "application/json",
                  "Content-Type": "application/json", **headers})
    opener = build_opener(ProxyHandler({}), NoRedirect())
    with opener.open(req, timeout=60) as res:
        body = res.read(MAX_RESPONSE + 1)
    if len(body) > MAX_RESPONSE:
        raise ValueError("response exceeds pilot budget")
    return json.loads(body)

def key(name):
    value = os.environ.get(name)
    if not value:
        raise ValueError("Missing " + name)
    return value

def model(name):
    value = key(name)
    if not re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", value):
        raise ValueError("invalid model identifier")
    if name == "GEMINI_MODEL" and "/" in value:
        raise ValueError("Use Gemini model ID without models/ prefix")
    return value

def candidate_urls(values):
    seen = set()
    result = []
    for url in values:
        if not isinstance(url, str) or len(url) > 2048 or re.search(r"[\x00-\x20\x7f]", url):
            continue
        try:
            u = urlsplit(url)
            if u.scheme != "https" or not u.hostname or u.username is not None or u.password is not None or u.fragment:
                continue
        except ValueError:
            continue
        if url not in seen:
            seen.add(url)
            result.append({"url": url, "outcome": "pending"})
    return result

def brave(query, call=api):
    response = call(BRAVE + "?" + urlencode({"q": query, "count": 10}),
                    {"X-Subscription-Token": key("BRAVE_SEARCH_API_KEY")})
    return [r.get("url") for r in response.get("web", {}).get("results", [])]

def groq_queries(subject, fixed, call=api):
    response = call(GROQ, {"Authorization": "Bearer " + key("GROQ_API_KEY")},
                    {"model": model("GROQ_MODEL"),
                     "messages": [{"role": "system", "content":
                       "Generate exactly two public web search queries for sewing machine technical manuals. "
                       "Return JSON object with queries array. No guessed URLs, credentials, login bypass or numeric enumeration."},
                       {"role": "user", "content": json.dumps({"subject": subject, "baseline_queries": fixed})}],
                     "response_format": {"type": "json_object"}, "max_tokens": 300})
    values = json.loads(response["choices"][0]["message"]["content"])["queries"]
    if (not isinstance(values, list) or len(values) != 2 or len(set(values)) != 2
            or any(not isinstance(v, str) or not 1 <= len(v) <= 300
                   or re.search(r"[\x00-\x1f\x7f]", v) for v in values)):
        raise ValueError("invalid Groq query output")
    return values, response.get("usage", {})

def gemini(subject, fixed, call=api):
    response = call(GEMINI + model("GEMINI_MODEL") + ":generateContent",
                    {"x-goog-api-key": key("GEMINI_API_KEY")},
                    {"contents": [{"parts": [{"text":
                      "Find publicly indexed technical manual catalogs and PDF source pages for this subject. "
                      "Use Google Search; do not guess URLs or seek login-only documents. "
                      + json.dumps({"subject": subject, "queries": fixed})}]}],
                     "tools": [{"google_search": {}}],
                     "generationConfig": {"maxOutputTokens": 1024}})
    urls, queries = [], []
    for item in response.get("candidates", []):
        meta = item.get("groundingMetadata", {})
        queries.extend(meta.get("webSearchQueries", []))
        urls.extend(c.get("web", {}).get("uri") for c in meta.get("groundingChunks", []))
    if not queries:
        raise ValueError("No recorded Google Search queries; not a grounded run")
    # Grounding URIs may be redirect links. Keep pending; never follow in pilot.
    return urls, queries, response.get("usageMetadata", {})

def collect(arm, subject, fixed, call=api):
    if len(fixed) != 2 or len(set(fixed)) != 2 or any(not 1 <= len(v) <= 300 for v in fixed):
        raise ValueError("exactly two distinct baseline queries required")
    started = time.monotonic()
    usage = {}
    if arm == "B":
        queries = fixed
        urls = [u for q in queries for u in brave(q, call)]
    elif arm == "C":
        queries, usage = groq_queries(subject, fixed, call)
        urls = [u for q in queries for u in brave(q, call)]
    elif arm == "D":
        urls, queries, usage = gemini(subject, fixed, call)
    else:
        raise ValueError("unknown arm")
    return {"candidates": candidate_urls(urls), "queries": queries,
            "usage": usage, "elapsed_seconds": round(time.monotonic() - started, 3),
            "provider_arm": arm, "review_required": True}

class SelfTest(unittest.TestCase):
    def test_candidates(self):
        self.assertEqual(candidate_urls(["https://example.org/a", "https://example.org/a",
                                         "http://example.org/a", "https://u:p@example.org/a",
                                         None, "https://example.org/a#x"]),
                         [{"url": "https://example.org/a", "outcome": "pending"}])
    def test_brave(self):
        from unittest.mock import patch
        with patch.dict(os.environ, {"BRAVE_SEARCH_API_KEY": "fixture"}):
            result = collect("B", "test", ["one", "two"],
                lambda url, headers, payload=None: {"web": {"results": [{"url": "https://example.org/a"}]}})
        self.assertEqual(len(result["candidates"]), 1)
        self.assertTrue(result["review_required"])
    def test_groq_budget(self):
        from unittest.mock import patch
        calls = []
        def fake(url, headers, payload=None):
            calls.append(url)
            if url == GROQ:
                return {"choices": [{"message": {"content": json.dumps({"queries": ["alpha", "beta"]})}}],
                        "usage": {"total_tokens": 20}}
            return {"web": {"results": [{"url": "https://example.org/a"}]}}
        with patch.dict(os.environ, {"BRAVE_SEARCH_API_KEY": "fixture",
                                    "GROQ_API_KEY": "fixture", "GROQ_MODEL": "fixture"}):
            result = collect("C", "test", ["one", "two"], fake)
        self.assertEqual(len(calls), 3)
        self.assertEqual(result["queries"], ["alpha", "beta"])
        self.assertEqual(result["usage"]["total_tokens"], 20)
        self.assertEqual(len(result["candidates"]), 1)
    def test_grounded_gemini(self):
        from unittest.mock import patch
        response = {"candidates": [{"content": {"parts": [{"text": "https://example.org/guessed"}]},
                     "groundingMetadata": {"webSearchQueries": ["manual search"],
                         "groundingChunks": [{"web": {"uri": "https://example.org/source"}}]}}],
                    "usageMetadata": {"totalTokenCount": 12}}
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fixture", "GEMINI_MODEL": "fixture"}):
            result = collect("D", "test", ["one", "two"], lambda *args: response)
        self.assertEqual(result["candidates"], [{"url": "https://example.org/source", "outcome": "pending"}])
        self.assertEqual(result["queries"], ["manual search"])
        self.assertEqual(result["usage"]["totalTokenCount"], 12)
    def test_bad_groq_queries(self):
        from unittest.mock import patch
        response = {"choices": [{"message": {"content": json.dumps({"queries": ["same", "same"]})}}]}
        with patch.dict(os.environ, {"GROQ_API_KEY": "fixture", "GROQ_MODEL": "fixture"}):
            with self.assertRaisesRegex(ValueError, "invalid Groq"):
                collect("C", "test", ["one", "two"], lambda *args: response)
    def test_no_grounding(self):
        from unittest.mock import patch
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fixture", "GEMINI_MODEL": "fixture"}):
            with self.assertRaisesRegex(ValueError, "No recorded"):
                collect("D", "test", ["one", "two"], lambda *args: {"candidates": [{}]})
    def test_block_endpoint(self):
        with self.assertRaisesRegex(ValueError, "unapproved"):
            api("https://example.org/", {})

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--live", action="store_true", help="explicit opt-in to paid API calls")
    parser.add_argument("--arm", choices=["B", "C", "D"])
    parser.add_argument("--subject")
    parser.add_argument("--query", action="append", default=[])
    args = parser.parse_args()
    if args.self_test:
        unittest.main(argv=["discovery_probe"], verbosity=2)
    elif args.live and args.arm and args.subject:
        try:
            print(json.dumps(collect(args.arm, args.subject, args.query), ensure_ascii=False, indent=2))
        except HTTPError as e:
            sys.exit("Provider HTTP error " + str(e.code))
        except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
            # Do not print provider responses, URLs with keys, or headers.
            sys.exit("Pilot failed: " + type(e).__name__)
    else:
        parser.error("use --self-test or explicit --live with arm, subject and two queries")
