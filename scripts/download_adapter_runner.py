#!/usr/bin/env python3
"""Unprivileged external-tool runner. All HTTP is relayed through a Unix socket.
Never run this script outside the dedicated PrivateNetwork systemd unit."""
import argparse
import http.server
import json
import os
from pathlib import Path
import socket
import subprocess
import threading
from urllib.parse import urlsplit,urljoin

TOOLS=("httrack","wget","scrapy","playwright","aria2")
MAX_BODY=200_000_000

from contextlib import contextmanager

@contextmanager
def exchange_stream(sockpath,value,method="GET",range_header=""):
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
        s.settimeout(1200)
        s.connect(str(sockpath))
        s.sendall(json.dumps({"url":value,"method":method,"range":range_header},separators=(",",":")).encode()+b"\n")
        with s.makefile("rb") as f:
            header=json.loads(f.readline(8193))
            size=header["size"]
            if type(size)!=int or not 0<=size<=MAX_BODY:raise ValueError("Invalid relay size")
            yield header,f

def exchange(sockpath,value,method="GET",range_header=""):
    with exchange_stream(sockpath,value,method,range_header) as (header,f):
        size=header["size"];body=f.read(size)
        if len(body)!=size:raise OSError("Short relay response")
        return header,body

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("tool",choices=TOOLS)
    ap.add_argument("work",type=Path)
    a=ap.parse_args()
    work=a.work
    if os.getuid()==0:raise RuntimeError("Runner must be unprivileged")
    spec=json.loads((work/"request.json").read_text())
    seed=spec["url"];host=urlsplit(seed).hostname
    sock=work/"broker.sock";out=work/"out"
    out.mkdir(mode=0o700,exist_ok=True)
    os.chdir(out)
    os.environ["HOME"]=str(out)
    os.environ["XDG_CACHE_HOME"]=str(out/"cache")
    # The service must have a network namespace containing only loopback.
    # /proc/net/dev reflects this process's network namespace. Unlike
    # if_nameindex(), it does not require an AF_NETLINK socket.
    interfaces={line.split(":",1)[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:] if ":" in line}
    if interfaces!={"lo"}:raise RuntimeError("Private network not established")
    # Fail closed if the host's manager socket or production tree is visible.
    for protected in (Path("/run/systemd/private"),Path("/run/dbus/system_bus_socket"),Path("/home/office.multititekindo.com/port3/MANUAL BOOK")):
        if os.access(protected,os.R_OK):raise RuntimeError("Unexpected host access")
    probe=out/".write-probe"
    with probe.open("xb") as f:f.write(b"ok")
    probe.unlink()
    print("ADAPTER STARTUP: private loopback and workspace verified",flush=True)
    class Relay(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_HEAD(self):self.relay("HEAD")
        def do_GET(self):self.relay("GET")
        def relay(self,method):
            try:
                if not self.path.startswith("/") or self.path.startswith("//"):raise ValueError("Invalid path")
                remote="https://"+host+self.path
                if a.tool=="aria2":
                    # Stream verified remote chunks instead of buffering the whole PDF.
                    with exchange_stream(sock,remote,method,self.headers.get("Range","")) as (h,f):
                        self.send_response(h["status"])
                        self.send_header("Content-Type",h.get("type","application/octet-stream"))
                        self.send_header("Content-Length",str(h.get("length",h["size"]) if method=="HEAD" else h["size"]))
                        if h.get("range"):self.send_header("Content-Range",h["range"])
                        if h.get("accept_ranges"):self.send_header("Accept-Ranges","bytes")
                        self.end_headers()
                        left=h["size"]
                        while left:
                            block=f.read(min(left,65536))
                            if not block:raise OSError("Short transfer")
                            self.wfile.write(block);left-=len(block)
                    return
                h,body=exchange(sock,remote,method,self.headers.get("Range",""))
                ctype=h.get("type","application/octet-stream")
                if h["status"]==200 and "html" in ctype and a.tool!="aria2":
                    # Preserve relative URLs; rewrite literal absolute same-host URLs.
                    local="http://127.0.0.1:"+str(self.server.server_port)
                    body=body.replace(("https://"+host).encode(),local.encode()).replace(("//"+host).encode(),local.encode())
                self.send_response(h["status"])
                self.send_header("Content-Type",ctype)
                self.send_header("Content-Length",str(h.get("length",len(body)) if method=="HEAD" else len(body)))
                if h.get("range"):self.send_header("Content-Range",h["range"])
                if h.get("accept_ranges"):self.send_header("Accept-Ranges","bytes")
                self.end_headers()
                if method!="HEAD":self.wfile.write(body)
            except (OSError,ValueError,KeyError,TypeError) as exc:
                print("RELAY ERROR: "+type(exc).__name__,flush=True)
                try:self.send_error(502)
                except OSError:pass
    server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Relay)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    u=urlsplit(seed);local="http://127.0.0.1:"+str(server.server_port)+(u.path or "/")
    if u.query:local+="?"+u.query
    env={"PATH":"/usr/bin:/bin","HOME":str(out),"LC_ALL":"C","PLAYWRIGHT_BROWSERS_PATH":"/opt/multitek-download-adapters/browsers","NO_PROXY":"*","no_proxy":"*"}
    print("ADAPTER LOOPBACK RELAY READY: "+a.tool,flush=True)
    if a.tool=="httrack":
        cmd=["/usr/bin/httrack",local,"-O",str(out/"mirror"),"-r2","-c1","-A250000","-s2","-q","-v","-*","+127.0.0.1:"+str(server.server_port)+"/*"]
    elif a.tool=="wget":
        cmd=["/usr/bin/wget","--no-config","--no-proxy","--recursive","--level=2","--no-host-directories","--no-parent","--max-redirect=0","--tries=1","--timeout=60","--wait=1","--limit-rate=250k","--quota=32m","--directory-prefix="+str(out/"mirror"),local]
    elif a.tool=="aria2":
        cmd=["/usr/bin/aria2c","--no-conf","--no-netrc","--no-proxy=*","--max-connection-per-server=1","--split=1","--max-concurrent-downloads=1","--max-tries=3","--retry-wait=3","--timeout=120","--connect-timeout=10","--continue=true","--allow-overwrite=false","--auto-file-renaming=false","--file-allocation=none","--check-certificate=true","--dir="+str(out),"--out=transfer.pdf",local]
    elif a.tool=="scrapy":
        import scrapy
        from scrapy.crawler import CrawlerProcess
        from scrapy.linkextractors import LinkExtractor
        class Spider(scrapy.Spider):
            name="multitek"
            start_urls=[local]
            custom_settings={"ROBOTSTXT_OBEY":False,"CONCURRENT_REQUESTS":1,"DOWNLOAD_DELAY":1,"DEPTH_LIMIT":2,"CLOSESPIDER_PAGECOUNT":12,"DOWNLOAD_TIMEOUT":100,"RETRY_ENABLED":False,"REDIRECT_ENABLED":False,"TELNETCONSOLE_ENABLED":False,"COOKIES_ENABLED":False,"LOG_LEVEL":"WARNING"}
            # Upstream Scrapy lxml/Parsel extraction, not an independent downloader.
            extractor=LinkExtractor(tags=("a","area","iframe","embed","object"),attrs=("href","src","data","data-pdf","data-pdf-url","data-download-url"),deny_extensions=["png","jpg","jpeg","gif","webp","css","js","svg","mp4","mp3","woff","woff2"])
            def parse(self,response):
                if not hasattr(response,"xpath"):return
                for link in self.extractor.extract_links(response):
                    if urlsplit(link.url).netloc==urlsplit(local).netloc:
                        yield scrapy.Request(link.url,callback=self.parse)
        process=CrawlerProcess();process.crawl(Spider);process.start()
        return
    else:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,chromium_sandbox=True)
            context=browser.new_context(service_workers="block",accept_downloads=False)
            def route(r):
                req=r.request
                # Avoid spending the relay budget on decorative assets; retain
                # document/script/XHR/fetch requests through the original broker.
                if req.method!="GET" or urlsplit(req.url).hostname!=host or req.resource_type in ("image","font","media"):
                    r.abort();return
                try:
                    h,body=exchange(sock,req.url)
                    r.fulfill(status=h["status"],content_type=h.get("type","application/octet-stream"),body=body)
                except Exception:r.abort()
            context.route("**/*",route)
            page=context.new_page()
            try:
                page.goto(seed,wait_until="domcontentloaded",timeout=60000)
                page.wait_for_timeout(4000)
                # Reuse upstream Parsel (already a Scrapy dependency) to extract
                # structured document metadata from the rendered DOM.
                # Do not fetch PDF candidates again in the browser.
                from parsel import Selector
                html=page.content()[:5_000_000]
                (out/"rendered.html").write_text(html)
                structured=[]
                total=0
                for value in Selector(text=html).css('script[type="application/ld+json"]::text').getall()[:10]:
                    if len(value)>200000 or total+len(value)>500000:continue
                    try:structured.append(json.loads(value));total+=len(value)
                    except (ValueError,RecursionError):continue
                (out/"structured.json").write_text(json.dumps(structured,ensure_ascii=False))
            finally:browser.close()
        return
    result=subprocess.run(cmd,env=env,stdin=subprocess.DEVNULL,timeout=1500 if a.tool=="aria2" else 180)
    print("ADAPTER BINARY EXIT: "+str(result.returncode),flush=True)
    if result.returncode:raise SystemExit(result.returncode)

if __name__=="__main__":main()
