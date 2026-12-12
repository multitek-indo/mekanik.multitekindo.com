#!/usr/bin/env python3
"""Real adapter binaries/browser in private systemd units; synthetic upstream only."""
import os
from pathlib import Path
import tempfile
import traceback
from unittest.mock import patch
from urllib.robotparser import RobotFileParser
import document_pipeline as p
import download_adapters as adapters
import download_range as ranges
import bulk_download as bulk

PDF=b"%PDF-1.4\n"+b"synthetic transport fixture\n"*30+b"%%EOF\n"
HOST="example.org"
SEED="https://example.org/catalog"
TARGET="https://example.org/manual.pdf"
DYNAMIC="https://example.org/dynamic.pdf"
JSON_PDF="https://example.org/api-manual.pdf"
STRUCTURED_PDF="https://example.org/structured.pdf"

def main():
    assert os.geteuid()==0
    with tempfile.TemporaryDirectory(prefix="mtk-adapter-qa-",dir="/run") as d:
        root=Path(d);root.chmod(0o700)
        runtime=root/"runtime";runtime.mkdir(mode=0o755)
        vault=root/"vault";vault.mkdir(mode=0o700)
        # Child sees only bind-mounted code and per-job relay; no upstream network.
        robot=RobotFileParser();robot.parse(["User-agent: *","Allow: /"])
        j={"id":"a"*32,"host":HOST,"bytes":0}
        calls=[]
        def raw(value,host,target,run,maximum):
            assert host==HOST
            calls.append(value)
            if value.endswith("/robots.txt"):body=b"User-agent: *\nAllow: /\n";kind="text/plain"
            elif value==SEED:body=b'<html><body><a href="/manual.pdf">Manual PDF</a><script>const a=document.createElement("a");a.href="/dynamic.pdf";a.textContent="Dynamic PDF";document.body.appendChild(a);fetch("/api/documents").then(r=>r.json())</script><script type="application/ld+json">{"contentUrl":"/structured.pdf"}</script></body></html>';kind="text/html"
            elif value=="https://example.org/api/documents":body=b'{"files":[{"url":"/api-manual.pdf"},{"url":"https://unapproved.example.org/blocked.pdf"}]}';kind="application/json"
            elif value in (TARGET,DYNAMIC,JSON_PDF,STRUCTURED_PDF):body=PDF;kind="application/pdf"
            else:raise bulk.NotFound("fixture 404")
            assert len(body)<=maximum
            target.write_bytes(body);return kind
        with patch.object(adapters,"RUNTIME",runtime),patch.object(adapters,"LIB",Path(__file__).resolve().parent),patch.object(p,"VAULT",vault),patch.object(p,"save",lambda:None),patch.object(bulk,"raw",side_effect=raw):
            results={}
            for tool in adapters.DISCOVERY:
                print("\n========== "+tool.upper()+" ==========",flush=True)
                try:
                    j["bytes"]=0
                    with p.scratch() as (folder,run,copy):
                        result=adapters.execute(p,j,tool,SEED,folder,run,robot,diagnostics=True)
                    expected=DYNAMIC if tool=="playwright" else TARGET
                    assert expected in result["links"],(tool,result)
                    assert result["status"]=="complete",(tool,result)
                    if tool=="playwright":
                        assert JSON_PDF in result["links"] and STRUCTURED_PDF in result["links"],result
                        assert "https://unapproved.example.org/blocked.pdf" not in result["links"],result
                        print("PLAYWRIGHT / PARSEL / PUBLIC JSON DISCOVERY: PASS",flush=True)
                    results[tool]="PASS"
                    print(tool.upper()+": REAL RUNNER / DISCOVERY PASS",flush=True)
                except Exception:
                    results[tool]="FAIL"
                    traceback.print_exc()
            print("\n========== ARIA2 ==========",flush=True)
            try:
                pieces=[]
                j["bytes"]=0
                def request(self,start,end,validator=None):
                    pieces.append((start,end))
                    target=self.folder/"mock-range";target.write_bytes(PDF[start:end+1])
                    return target,len(PDF),'"fixture-etag"',"application/pdf"
                with patch.object(ranges,"CHUNK",128),patch.object(ranges.Transfer,"request",request):
                    for attempt in range(2):
                        with p.scratch() as (folder,run,copy):
                            result=adapters.execute(p,j,"aria2",TARGET,folder,run,robot,diagnostics=True)
                            assert result["path"].read_bytes()==PDF and result["range_supported"]
                        if attempt==0:count=len(pieces)
                    assert len(pieces)==count+1,(count,pieces)
                results["aria2"]="PASS"
                print("ARIA2: REAL RUNNER / VERIFIED RANGE / RESUME CACHE PASS",flush=True)
            except Exception:
                results["aria2"]="FAIL"
                traceback.print_exc()
            print("\n========== EXTERNAL ADAPTER SUMMARY ==========",flush=True)
            for tool,status in results.items():print(tool.upper()+": "+status,flush=True)
            if len(results)!=len(adapters.TOOLS) or any(v!="PASS" for v in results.values()):
                raise SystemExit("ALL EXTERNAL DOWNLOAD ADAPTERS: SMOKE FAIL")
        print("ALL EXTERNAL DOWNLOAD ADAPTERS: SMOKE PASS",flush=True)

if __name__=="__main__":main()
