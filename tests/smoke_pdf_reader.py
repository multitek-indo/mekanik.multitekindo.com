"""Offline HTTP test with PyMuPDF and eng OCR. Optional --chinese-scan and --browser."""
from pathlib import Path
import os
import hashlib
import json
import subprocess
import tempfile
import sys
import socket
import shutil
import time
import urllib.request
import fitz
import http.client
import io
from PIL import Image, ImageDraw, ImageFont

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import manual_index as index
import page_layout


def setup(d):
    folder=Path(d)/"manuals"
    folder.mkdir()
    pdf=folder/"fixture.pdf"
    doc=fitz.open()
    for items in [["电压","编码器","故障代码","P-23"],["速度","电机堵转","CN4"],["请检查 P-23 参数和 CN4 接口"]]:
        page=doc.new_page()
        for i,item in enumerate(items):
            page.insert_text((55,105+i*65),item,fontname="china-s",fontsize=20)
    image=Image.new("RGB",(1000,1400),"white")
    font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",44)
    draw=ImageDraw.Draw(image)
    for i,text in enumerate(["Voltage","Encoder","Speed","Motor"]):
        draw.text((50,115+i*120),text,font=font,fill="black")
    raw=io.BytesIO()
    image.save(raw,format="PNG")
    page=doc.new_page()
    page.insert_image(page.rect,stream=raw.getvalue())
    if "--chinese-scan" in sys.argv:
        image=Image.new("RGB",(1000,1400),"white")
        font=ImageFont.truetype("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",55,index=2)
        draw=ImageDraw.Draw(image)
        for i,text in enumerate(["电压","编码器","故障代码","电机堵转"]):
            draw.text((80,115+i*120),text,font=font,fill="black")
        raw=io.BytesIO()
        image.save(raw,format="PNG")
        page=doc.new_page()
        page.insert_image(page.rect,stream=raw.getvalue())
    doc.save(pdf)
    sha=hashlib.sha256(pdf.read_bytes()).hexdigest()
    approval,db=Path(d)/"approved.json",Path(d)/"manuals.sqlite"
    approval.write_text(json.dumps({"schema":1,"documents":[{"path":pdf.name,
        "sha256":sha,"approved":True,"brand":"JACK","model":"A4B"}]}))
    index.build(folder,approval,db)
    code=hashlib.sha256(pdf.name.encode()).hexdigest()
    policy=Path(d)/"document-access.json"
    policy.write_text(json.dumps(dict(schema=1,enabled=False,manual=[],keywords=[],
                                 matches=[],covers=[],verified_incomplete=[])))
    assert page_layout.extract(code,3,sha,"id",False,folder,db)["blocks"][0]["text"]=="请检查 P-23 参数和 CN4 接口"
    return folder,db,code


def api_test(port,code):
    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=50)
    def get(path,**headers):
        conn.request("GET",path,headers=headers)
        response=conn.getresponse()
        body=response.read()
        assert response.status in (200,204),(response.status,body[:100])
        return response,body
    cookie=get("/api/session")[0].getheader("Set-Cookie").split(";")[0]
    get("/api/view/"+code,cookie=cookie)
    cases=[(1,"id","tegangan"),(1,"en","voltage"),(2,"id","kecepatan"),(4,"id","tegangan")]
    if "--chinese-scan" in sys.argv:
        cases.append((5,"id","motor macet"))
    for n,target,expected in cases:
        response,png=get(f"/api/page/{code}/{n}",cookie=cookie)
        assert png.startswith(b"\x89PNG")
        tag=response.getheader("X-MTK-Source")
        query=f"/api/document/{code}/page/{n}/translation?target={target}"
        response,body=get(query,cookie=cookie,**{"X-MTK-Source":tag})
        data=json.loads(body)
        assert response.getheader("Cache-Control")=="no-store"
        assert expected in [b["translated"] for b in data["blocks"]],data
        assert data["method"]==("ocr" if n>=4 else "pdf-text")
        assert data["page"]==n and data["target"]==target
        if n==5:
            assert [b["translated"] for b in data["blocks"]]==["tegangan","encoder","kode kerusakan","motor macet"]
        print(n,target,data,flush=True)
    conn.close()


def browser_test(url):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which("chromium"), headless=True)
        for w,h in ((1366,860),(390,844)):
            page=browser.new_page(viewport={"width":w,"height":h},locale="id-ID")
            page.set_default_timeout(9000)
            errors=[]
            page.on("pageerror",lambda err:errors.append(str(err)))
            page.route("**/*",lambda route:route.continue_() if route.request.url.startswith(url.split("?")[0]) else route.abort())
            page.goto(url)
            bar=page.locator(".pdf-language select")
            texts=page.locator(".pdf-line")
            texts.first.wait_for()
            assert texts.all_text_contents()==["tegangan","encoder","kode kerusakan","P-23"],texts.all_text_contents()
            assert bar.nth(1).input_value()=="id"
            assert page.locator(".pdf-stage").evaluate("e=>e.scrollWidth<=e.clientWidth")
            assert page.locator(".pdf-result").bounding_box()["height"]>120
            if os.getenv("MTK_SCREEN_DIR"):
                page.screenshot(path=os.path.join(os.environ["MTK_SCREEN_DIR"],str(w)+".png"))
            bar.nth(0).select_option("translated")
            texts.first.click()
            page.locator(".pdf-correspondence").wait_for()
            assert bar.first.input_value()=="split"
            bar.nth(1).select_option("ja")
            bar.nth(1).select_option("en")
            page.locator(".pdf-line",has_text="voltage").wait_for()
            page.locator(".pdf-result-head button").last.click()
            page.locator(".pdf-line",has_text="speed").wait_for()
            assert "CN4" in texts.all_text_contents()
            bar.first.select_option("original")
            assert not page.locator(".pdf-result").is_visible()
            assert page.locator("#pdf-content img").first.is_visible()
            page.locator("#pdf-close").click()
            assert not page.locator(".pdf-result").count()
            assert not errors,errors
            print(w, "Chinese PDF -> ID/EN via real glossary, navigation, mode, highlight, close: PASS")
            page.close()
        browser.close()


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as d:
        root,db,code=setup(d)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=sock.getsockname()[1]
        env={k:v for k,v in os.environ.items() if not k.startswith("MTK_") and k!="NODE_ENV"}
        env.update(PORT=str(port),MTK_PYTHON=sys.executable,MTK_MANUAL_ROOT=str(root),
                   MTK_INDEX_DB=str(db),MTK_PDF_TRANSLATE="1")
        server=subprocess.Popen(["node","server.js"],cwd=ROOT,env=env)
        try:
            base="http://127.0.0.1:"+str(port)+"/"
            for i in range(60):
                try:
                    with urllib.request.urlopen(base,timeout=1) as response:
                        if response.status==200:break
                except OSError:time.sleep(.10)
            api_test(port,code)
            if "--browser" in sys.argv:
                browser_test(base+"?manual="+code)
        finally:
            server.terminate()
            server.wait(8)
