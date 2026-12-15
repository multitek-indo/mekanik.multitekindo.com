#!/usr/bin/env python3
"""Offline Phase-0 scorer. No network, credentials, downloads or production writes."""
import argparse
import json
import re
import unittest
from pathlib import Path
from urllib.parse import urlsplit

ARMS = ("A", "B", "C", "D")
OUTCOMES = {"pending", "irrelevant", "relevant", "verified_pdf", "blocked"}

def score(data):
    if data.get("schema") != 1 or data.get("kind") not in ("fixture", "observed"):
        raise ValueError("schema/kind required")
    cases = data["cases"]
    ids = [c["id"] for c in cases]
    if not ids or len(ids) != len(set(ids)):
        raise ValueError("unique case IDs required")
    report = {}
    for arm in ARMS:
        total = dict(cases=0, candidates=0, reviewed=0, relevant=0,
                     verified_urls=0, blocked=0, pending=0)
        hashes = set()
        for c in cases:
            run = c["arms"].get(arm)
            if run is None:
                continue
            total["cases"] += 1
            seen = set()
            for row in run["candidates"]:
                url = row["url"]
                u = urlsplit(url)
                if (u.scheme != "https" or not u.hostname or u.username is not None
                        or u.password is not None or u.fragment or
                        re.search(r"[\x00-\x20\x7f]", url)):
                    raise ValueError("candidate must be an explicit HTTPS URL without credentials")
                if url in seen:
                    raise ValueError("duplicate candidate in case/arm")
                seen.add(url)
                status = row["outcome"]
                if status not in OUTCOMES:
                    raise ValueError("invalid outcome")
                total["candidates"] += 1
                if status == "pending":
                    total["pending"] += 1
                    continue
                if not str(row.get("evidence", "")).strip():
                    raise ValueError("reviewed outcomes require evidence")
                total["reviewed"] += 1
                if status == "blocked":
                    total["blocked"] += 1
                if status in ("relevant", "verified_pdf"):
                    total["relevant"] += 1
                if status == "verified_pdf":
                    sha = row.get("sha256", "")
                    if not re.fullmatch(r"[a-f0-9]{64}", sha):
                        raise ValueError("verified PDF requires SHA-256")
                    if row.get("pdf_health_pass") is not True or row.get("authorized") is not True:
                        raise ValueError("verified PDF requires authorization and health PASS")
                    hashes.add(sha)
                    total["verified_urls"] += 1
        total["unique_verified_pdfs"] = len(hashes)
        total["review_coverage"] = (total["reviewed"] / total["candidates"]
                                    if total["candidates"] else None)
        total["reviewed_relevance"] = (total["relevant"] / total["reviewed"]
                                       if total["reviewed"] else None)
        report[arm] = total
    common = all(report[a]["cases"] == len(cases) and not report[a]["pending"] for a in ARMS)
    base = report["A"]["unique_verified_pdfs"]
    for arm in ARMS:
        report[arm]["verified_yield_uplift_vs_A"] = (
            (report[arm]["unique_verified_pdfs"] - base) / base if common and base else None)
    return {"kind": data["kind"], "case_count": len(cases),
            "all_arms_reviewed": common, "arms": report,
            "release_eligible": False,
            "note": "Scoring only. Provider, transfer, host QA and security gates are separate."}

class SelfTest(unittest.TestCase):
    def fixture(self):
        good = {"url": "https://example.org/a.pdf", "outcome": "verified_pdf",
                "evidence": "synthetic only", "sha256": "a"*64,
                "pdf_health_pass": True, "authorized": True}
        return {"schema": 1, "kind": "fixture", "cases": [{"id": "one", "arms": {
            "A": {"candidates": [good.copy()]},
            "B": {"candidates": [good.copy(), dict(good, url="https://example.org/b.pdf")]},
            "C": {"candidates": []}, "D": {"candidates": []}}}]}
    def test_hash_dedup(self):
        r = score(self.fixture())
        self.assertEqual(r["arms"]["B"]["verified_urls"], 2)
        self.assertEqual(r["arms"]["B"]["unique_verified_pdfs"], 1)
        self.assertEqual(r["arms"]["B"]["verified_yield_uplift_vs_A"], 0)
        self.assertFalse(r["release_eligible"])
    def test_pending(self):
        d = self.fixture()
        d["cases"][0]["arms"]["D"]["candidates"] = [
            {"url": "https://example.org/new.pdf", "outcome": "pending"}]
        r = score(d)
        self.assertFalse(r["all_arms_reviewed"])
        self.assertIsNone(r["arms"]["B"]["verified_yield_uplift_vs_A"])
    def test_missing_arm(self):
        d = self.fixture()
        del d["cases"][0]["arms"]["D"]
        self.assertFalse(score(d)["all_arms_reviewed"])
    def test_missing_hash(self):
        d = self.fixture()
        del d["cases"][0]["arms"]["A"]["candidates"][0]["sha256"]
        with self.assertRaises(ValueError):
            score(d)
    def test_unauthorized(self):
        d = self.fixture()
        d["cases"][0]["arms"]["A"]["candidates"][0]["authorized"] = False
        with self.assertRaises(ValueError):
            score(d)
    def test_unsafe_url(self):
        d = self.fixture()
        d["cases"][0]["arms"]["A"]["candidates"][0]["url"] = "https://user:pass@example.org/a"
        with self.assertRaises(ValueError):
            score(d)
    def test_duplicate_url(self):
        d = self.fixture()
        rows = d["cases"][0]["arms"]["A"]["candidates"]
        rows.append(rows[0].copy())
        with self.assertRaises(ValueError):
            score(d)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", type=Path)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        unittest.main(argv=["discovery_feasibility"], verbosity=2)
    elif args.input:
        print(json.dumps(score(json.loads(args.input.read_text(encoding="utf-8"))), indent=2))
    else:
        parser.error("input or --self-test required")
