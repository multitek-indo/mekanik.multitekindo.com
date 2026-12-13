#!/usr/bin/env python3
"""Collect authored UI messages and optionally translate only missing UI strings.
No database, PDF, user input or runtime text is read by this tool."""
import argparse
import collections
import json
import os
import re
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
CAT = ROOT / "data/i18n.js"
PREFIX = "globalThis.MTK_TRANSLATIONS = "
LANGS = ("en", "zh-Hans", "ja", "th", "fil", "vi")
SKIP = {"script", "style", "noscript", "svg", "code", "pre"}
VOID = {"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}
class Extract(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.messages = set()
        self.stack = []
    def add(self, value):
        if value and any(c.isalpha() for c in value):
            self.messages.add(value.strip())
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        blocked = tag in SKIP or "data-no-i18n" in attrs or any(b for _,b in self.stack)
        if tag not in VOID:
            self.stack.append((tag,blocked))
        if not blocked and any(t == "body" for t,_ in self.stack):
            for attr in ("placeholder","title","aria-label"):
                self.add(attrs.get(attr))
    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag,attrs)
        if tag not in VOID:
            self.handle_endtag(tag)
    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                del self.stack[i:]
                break
    def handle_data(self, value):
        if any(t=="body" for t,_ in self.stack) and not any(b for _,b in self.stack):
            self.add(value)

def discover():
    messages = set()
    for path in (ROOT/"index.html", ROOT/"jobs.html"):
        parser = Extract()
        parser.feed(path.read_text(encoding="utf-8"))
        messages.update(parser.messages)
    for path in sorted((ROOT/"js").glob("*.js")):
        if path.name=="i18n.js":
            continue
        for match in re.finditer(r'MTKI\.t\(\s*("(?:[^"\\]|\\.)*")\s*\)',path.read_text(encoding="utf-8")):
            messages.add(json.loads(match.group(1)))
    return messages

def provider(text, lang):
    # Operator-supplied trusted endpoint; source is public authored UI only.
    endpoint = os.environ["MTK_I18N_TRANSLATE_URL"]
    target = {"zh-Hans":"zh","fil":"tl"}.get(lang,lang)
    payload = {"q":text,"source":"auto","target":target,"format":"text"}
    if os.environ.get("MTK_I18N_API_KEY"):
        payload["api_key"]=os.environ["MTK_I18N_API_KEY"]
    request=Request(endpoint,data=json.dumps(payload).encode(),headers={"Content-Type":"application/json"})
    with urlopen(request,timeout=15) as response:
        value=json.loads(response.read(65536))["translatedText"]
    if not isinstance(value,str) or not value.strip() or len(value)>max(1000,len(text)*8):
        raise ValueError("Invalid translation")
    return value

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--translate",action="store_true")
    p.add_argument("--check",action="store_true")
    p.add_argument("--limit",type=int,default=120)
    a=p.parse_args()
    if not a.check and os.environ.get("MTK_I18N_AUTO_TRANSLATE") == "1":
        a.translate = True
    if a.check and a.translate:
        p.error("--check is read-only")
    raw=CAT.read_text(encoding="utf-8")
    data=json.loads(raw.split(PREFIX,1)[1].strip().removesuffix(";"))
    before=json.dumps(data,sort_keys=True,ensure_ascii=False)
    active=discover()
    for s in sorted(active):
        data.setdefault(s,{})
    attempted=0
    errors=collections.Counter()
    if a.translate:
        if not os.environ.get("MTK_I18N_TRANSLATE_URL"):
            p.error("Set MTK_I18N_TRANSLATE_URL to a trusted translation endpoint")
        for s in sorted(active):
            for lang in LANGS:
                if data[s].get(lang) or attempted>=max(0,min(a.limit,1000)):
                    continue
                attempted+=1
                try:
                    data[s][lang]=provider(s,lang)
                except Exception as e:
                    errors[type(e).__name__]+=1
    missing={lang:sum(not data[s].get(lang) for s in active) for lang in LANGS}
    changed=before!=json.dumps(data,sort_keys=True,ensure_ascii=False)
    if changed and not a.check:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=CAT.parent,delete=False) as out:
            out.write("/* UI translation catalog; source text is the stable key. */\n"+PREFIX+json.dumps(data,ensure_ascii=False,indent=2,sort_keys=True)+";\n")
            name=out.name
        os.chmod(name,0o644)
        os.replace(name,CAT)
    print(json.dumps({"active_messages":len(active),"catalog_entries":len(data),"missing":missing,"provider_attempts":attempted,"provider_errors":dict(errors)},ensure_ascii=False))
    if (a.check and (changed or any(missing.values()))) or errors:
        raise SystemExit(1)

if __name__=="__main__":
    main()
