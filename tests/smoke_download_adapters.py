#!/usr/bin/env python3
"""Real adapter binaries/browser in private systemd units; synthetic upstream only."""
import os
from pathlib import Path
import tempfile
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
            elif value==SEED:body=b'<html><body><a href="/manual.pdf">Manual PDF</a><script>const a=document.createElement("a");a.href="/dynamic.pdf";a.textContent="Dynamic PDF";document.body.appendChild(a)</script></body></html>';kind="text/html"
            elif value in (TARGET,DYNAMIC):body=PDF;kind="application/pdf"
            else:raise bulk.NotFound("fixture 404")
            assert len(body)<=maximum
            target.write_bytes(body);return kind
        with patch.object(adapters,"RUNTIME",runtime),patch.object(adapters,"LIB",Path(__file__).resolve().parent),patch.object(p,"VAULT",vault),patch.object(p,"save",lambda:None),patch.object(bulk,"raw",side_effect=raw):
            for tool in adapters.DISCOVERY:
                with p.scratch() as (folder,run,_):
                    result=adapters.execute(p,j,tool,SEED,folder,run,robot)
                expected=DYNAMIC if tool=="playwright" else TARGET
                assert expected in result["links"],(tool,result)
                print(tool.upper()+": REAL RUNNER / DISCOVERY PASS",flush=True)
            pieces=[]
            def request(self,start,end,validator=None):
                pieces.append((start,end))
                target=self.folder/"mock-range";target.write_bytes(PDF[start:end+1])
                return target,len(PDF),'"fixture-etag"',"application/pdf"
            with patch.object(ranges,"CHUNK",128),patch.object(ranges.Transfer,"request",request):
                for attempt in range(2):
                    with p.scratch() as (folder,run,copy):
                        result=adapters.execute(p,j,"aria2",TARGET,folder,run,robot)
                        assert result["path"].read_bytes()==PDF and result["range_supported"]
                    if attempt==0:count=len(pieces)
                assert len(pieces)==count+1,(count,pieces)
            print("ARIA2: REAL RUNNER / VERIFIED RANGE / RESUME CACHE PASS",flush=True)
        print("ALL EXTERNAL DOWNLOAD ADAPTERS: SMOKE PASS",flush=True)

if __name__=="__main__":main()
