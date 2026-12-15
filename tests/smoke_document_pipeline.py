#!/usr/bin/env python3
"""Root-only isolated smoke test; no production paths, DB, requests or network."""
import csv
import errno
import sys
from contextlib import nullcontext
import grp
import hashlib
import json
import os
from pathlib import Path
import pwd
import sqlite3
import subprocess
import tempfile

import document_pipeline as p
import document_health as h
import bulk_download as bulk
from unittest.mock import patch

def pdf():
    data=b"%PDF-1.4\n"
    objects=[b"<< /Type /Catalog /Pages 2 0 R >>",b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources << >> /Contents 4 0 R >>"]
    stream=b"0 0 1 rg 20 20 100 100 re f\n"
    objects.append(b"<< /Length "+str(len(stream)).encode()+b" >>\nstream\n"+stream+b"endstream")
    offsets=[0]
    for n,obj in enumerate(objects,1):
        offsets.append(len(data));data+=str(n).encode()+b" 0 obj\n"+obj+b"\nendobj\n"
    start=len(data)
    data+=b"xref\n0 5\n0000000000 65535 f \n"
    for off in offsets[1:]:data+=("%010d 00000 n \n"%off).encode()
    return data+b"trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n"+str(start).encode()+b"\n%%EOF\n"

def main():
    assert os.geteuid()==0
    user=pwd.getpwnam("mekanik")
    gid=grp.getgrnam("mekanik").gr_gid
    worker=pwd.getpwnam("mtk-docworker")
    assert worker.pw_uid not in (0,user.pw_uid)
    os.umask(0o077)
    if len(sys.argv)>1:
        fixture=Path(sys.argv[1])
        assert len(sys.argv)==2 and fixture.parent==Path("/run") and fixture.name.startswith("mtk-cross-mount-")
        assert fixture.is_dir() and not fixture.is_symlink() and fixture.stat().st_uid==0
        assert {x.name for x in fixture.iterdir()}=={"manuals","vault"}
        for x in fixture.iterdir():assert x.is_dir() and not x.is_symlink() and not list(x.iterdir())
        context=nullcontext(str(fixture))
    else:
        context=tempfile.TemporaryDirectory(prefix="mtk-smoke-",dir="/var/tmp")
    with context as d:
        root=Path(d);os.chown(root,0,gid);root.chmod(0o750)
        p.ROOT=root/"manuals";p.DATA=root/"data";p.DB=p.DATA/"database";p.VAULT=root/"vault";p.CONTROL=root/"control"
        for folder in (p.ROOT,p.ROOT/"TEST",p.DATA,p.DB,p.DATA/"inventory",p.VAULT,p.VAULT/"originals",p.VAULT/"candidates",p.VAULT/"incoming",p.CONTROL,p.CONTROL/"requests",p.CONTROL/"exports"):
            folder.mkdir(mode=0o700,exist_ok=True)
        for folder in (p.CONTROL,p.CONTROL/"requests",p.CONTROL/"exports"):
            os.chown(folder,0,gid);folder.chmod(0o730 if folder.name=="requests" else 0o750)
        p.STATE={"schema":1,"records":{},"sources":{}}
        (p.DB/".incremental.lock").touch()
        (p.DB/".bulk-index.lock").touch()
        (p.DATA/"inventory/full-approved.json").write_text(json.dumps({"schema":1,"documents":[{"path":"TEST/baseline.pdf","approved":True}]}))
        (p.DB/"incremental-job.json").write_text('{"status":"idle"}')
        with sqlite3.connect(p.DB/"manuals.sqlite") as c:
            c.execute("create table docs(rel text)")
            c.execute("insert into docs values('TEST/published.pdf')")
        if len(sys.argv)>1:
            probe=p.VAULT/"probe";probe.write_bytes(b"probe")
            dest=p.ROOT/"probe"
            try:os.link(probe,dest)
            except OSError as e:assert e.errno==errno.EXDEV,e
            else:raise AssertionError("Fixture must reproduce EXDEV with separate mount boundaries")
            finally:probe.unlink();dest.unlink(missing_ok=True)
            print("CROSS-MOUNT EXDEV REPRODUCED: PASS",flush=True)
        src=p.ROOT/"TEST/valid.pdf";src.write_bytes(pdf())
        with p.scratch() as (folder,run,copy):
            original,sha=copy(src,h.digest(src))
            assert original.stat().st_uid==worker.pw_uid
            candidate,pages,kind=h.normalize(original,folder,run)
            assert candidate==original and pages==1 and kind=="VALID"
            h.render(original,1,folder/"page.png",run)
            m=run(["mutool","draw","-F","png","-r","96","-w","1200","-h","1200","-o",str(folder/"alternate.png"),str(original),"1"],30)
            assert m.returncode==0 and (folder/"alternate.png").is_file(),h.details(m)
            assert p.publish_new("TEST/imported.pdf",original)=="DUPLICATE"
        print("REAL QPDF / PDFINFO / POPPLER / MUPDF / DEDUP: PASS",flush=True)
        rel="TEST/broken.pdf";broken=p.ROOT/rel
        body=b"%PDF-1.4\ntruncated fixture"
        broken.write_bytes(body);sha=h.digest(broken);signature=h.sig(broken);key=p.ident(rel,sha)
        p.mark(key,rel,"QUARANTINE_PENDING","fixture only",sha=sha,signature=signature)
        decision=hashlib.sha256(json.dumps([rel,[sha,signature]],ensure_ascii=True,separators=(",",":")).encode()).hexdigest()
        state=p.DB/"auto-index-state.json"
        state.write_text(json.dumps({"decisions":{decision:{"action":"keep"}}}))
        try:p.replace_source(key,rel,sha,signature)
        except p.Busy:pass
        else:raise AssertionError("Keep bypassed")
        assert broken.read_bytes()==body
        state.unlink()
        p.replace_source(key,rel,sha,signature)
        assert not broken.exists()
        assert (p.VAULT/"originals"/(key+".pdf")).read_bytes()==body
        req=p.CONTROL/"requests"/(key+".json")
        subprocess.run(["/usr/bin/python3","-c","import sys;from pathlib import Path;Path(sys.argv[1]).write_text(sys.argv[2])",str(req),json.dumps({"id":key,"action":"restore"})],user=user.pw_uid,group=gid,extra_groups=[],check=True)
        assert p.request_one()
        assert broken.read_bytes()==body and p.STATE["records"][key]["status"]=="RESTORED"
        assert (p.VAULT/"originals"/(key+".pdf")).read_bytes()==body
        print("KEEP / QUARANTINE / ADMIN SPOOL / RESTORE: PASS",flush=True)
        rel="TEST/replace.pdf";target=p.ROOT/rel;target.write_bytes(body)
        sha=h.digest(target);signature=h.sig(target);key=p.ident(rel,sha)
        p.mark(key,rel,"CHECKING","fixture",sha=sha,signature=signature)
        p.replace_source(key,rel,sha,signature,src)
        assert target.read_bytes()==pdf()
        assert (p.VAULT/"originals"/(key+".pdf")).read_bytes()==body
        try:p.install_bytes(src,target,h.digest(src))
        except p.Busy:pass
        else:raise AssertionError("Occupied destination overwritten")
        assert target.read_bytes()==pdf()
        assert not list(target.parent.glob(".mtk-stage-*"))
        print("ATOMIC REPLACEMENT / NO OVERWRITE / STAGE CLEANUP: PASS",flush=True)
        for protected in ("TEST/baseline.pdf","TEST/published.pdf"):
            try:
                with p.index_guard(protected):raise AssertionError("Protected path mutable")
            except p.Busy:pass
        print("IMMUTABLE INDEXED PATHS: PASS",flush=True)
        # Exercise actual import_hikari with two synthetic audit rows:
        # one conflicting destination must not block the other.
        p.MOUNT=root
        work=root/"httrack-recovery/HIKARI";work.mkdir(parents=True)
        audit=work/"AUDIT-fixture";audit.mkdir();(audit/"candidates").mkdir()
        download=work/"CURL-fixture";download.mkdir();(download/"pdf").mkdir()
        (work/"audit-latest").symlink_to(audit);(work/"curl-latest").symlink_to(download)
        model=p.ROOT/"HIKARI/TEST";model.mkdir(parents=True)
        occupied=model/"conflict.pdf";occupied.write_bytes(b"%PDF-1.4\nexisting fixture")
        previous=occupied.read_bytes()
        pubs=[];audits=[]
        for name in ("conflict.pdf","valid.pdf"):
            url="https://example.org/"+name
            original=download/"pdf"/(hashlib.sha256(url.encode()).hexdigest()[:20]+".pdf")
            original.write_bytes(("%PDF-1.4\nfixture original "+name).encode())
            candidate=audit/"candidates"/name;candidate.write_bytes(pdf())
            sha=h.digest(original)
            pubs.append({"STATUS":"HOLD_QPDF","MODEL":"TEST","NAME":name,"URL":url,"SHA256":sha})
            audits.append({"STATUS":"PASS_NORMALIZED","MODEL":"TEST","NAME":name,"PAGES":1,"ORIGINAL_SHA":sha,"CANDIDATE_SHA":h.digest(candidate),"CANDIDATE":str(candidate),"DETAIL":""})
        for file,rows in ((download/"publication.tsv",pubs),(audit/"report.tsv",audits)):
            with file.open("w",newline="") as f:
                writer=csv.DictWriter(f,fieldnames=list(rows[0]),delimiter="\t");writer.writeheader();writer.writerows(rows)
        p.import_hikari()
        assert occupied.read_bytes()==previous
        assert (model/"valid.pdf").read_bytes()==pdf()
        key=p.ident("HIKARI/TEST/conflict.pdf",pubs[0]["SHA256"])
        assert p.STATE["records"][key]["status"]=="REVIEW" and p.STATE["records"][key]["candidate"]
        assert p.STATE["hikari_import_complete"]
        p.import_hikari()
        assert len(list(model.glob("*.pdf")))==2
        print("HIKARI MIGRATION / CONFLICT ISOLATION / IDEMPOTENCE: PASS",flush=True)
        # Use synthetic network responses, but real tools, queue, storage and
        # mount boundaries. Never contact a real vendor during smoke testing.
        req=bulk.request({"action":"bulk_create","url":"https://example.org/download","brand":"BULKTEST","mode":"auto","confirmed":True})
        (p.CONTROL/"requests"/("bulk-"+req["id"]+".json")).write_text(json.dumps(req))
        bulk.submit(p)
        def fake_raw(value,host,target,run,maximum):
            assert host=="example.org"
            if value.endswith("/robots.txt"):data=b"User-agent: *\nAllow: /\n";kind="text/plain"
            elif value.endswith("/download"):data=b'<html><a href="/docs/file.pdf" download="service.pdf">manual</a></html>';kind="text/html"
            elif value.endswith("/docs/file.pdf"):data=pdf();kind="application/pdf"
            elif value.endswith("/sitemap.xml"):raise bulk.NotFound("fixture 404")
            else:raise AssertionError(value)
            target.write_bytes(data);os.chown(target,worker.pw_uid,worker.pw_gid);target.chmod(0o400)
            return kind
        with patch.object(bulk,"raw",side_effect=fake_raw):
            for _ in range(3):assert bulk.work(p)
        j=p.STATE["bulk_jobs"][req["id"]]
        assert j["status"]=="complete" and j["imported"]==1 and j["pages"]==1,j
        assert (p.ROOT/"BULKTEST/download/service.pdf").read_bytes()==pdf()
        print("BULK JOB / DISCOVERY / REAL PDF INGESTION: PASS",flush=True)
        catalog="https://www.typicalinternational.com/ec/do/xagj/xagj~2000_1000~~1.html?_cid_=FS_20_30"
        cdn="https://img.typicalinternational.com/dwfile/fixture.pdf"
        req=bulk.request({"action":"bulk_create","url":catalog,"brand":"TYPICALTEST","mode":"auto","confirmed":True})
        (p.CONTROL/"requests"/("bulk-"+req["id"]+".json")).write_text(json.dumps(req))
        bulk.submit(p)
        requests=[]
        def typical_raw(value,host,target,run,maximum):
            assert host in ("www.typicalinternational.com","img.typicalinternational.com")
            assert value.startswith("https://"+host+"/")
            requests.append(value)
            if value.endswith("/robots.txt"):data=b"User-agent: *\nAllow: /\n";kind="text/plain"
            elif value==catalog:data=('<html><a href="'+cdn+'">manual</a></html>').encode();kind="text/html"
            elif value==cdn:data=pdf();kind="application/pdf"
            elif value.endswith("/sitemap.xml"):raise bulk.NotFound("fixture 404")
            else:raise AssertionError(value)
            target.write_bytes(data);os.chown(target,worker.pw_uid,worker.pw_gid);target.chmod(0o400)
            return kind
        with patch.object(bulk,"raw",side_effect=typical_raw):
            for _ in range(3):assert bulk.work(p)
        j=p.STATE["bulk_jobs"][req["id"]]
        assert j["status"]=="complete" and j["imported"]==1,j
        assert requests.index("https://img.typicalinternational.com/robots.txt")<requests.index(cdn)
        files=list((p.ROOT/"TYPICALTEST").rglob("*.pdf"))
        assert len(files)==1 and files[0].read_bytes()==pdf()
        print("TYPICAL QUERY / CDN ROBOTS / REAL PDF INGESTION: PASS",flush=True)
        # Reproduce a catalog with a login redirect before a public product.
        seed="https://example.org/catalog";private="https://example.org/user-center"
        product="https://example.org/product";final="https://example.org/public-product"
        pdf_url="https://example.org/docs/redirect-fixture.pdf"
        req=bulk.request({"action":"bulk_create","url":seed,"brand":"REDIRECTTEST","mode":"auto","confirmed":True})
        (p.CONTROL/"requests"/("bulk-"+req["id"]+".json")).write_text(json.dumps(req))
        bulk.submit(p)
        requests=[]
        def redirect_raw(value,host,target,run,maximum):
            assert host=="example.org"
            requests.append(value)
            if value.endswith("/robots.txt"):data=b"User-agent: *\nAllow: /\n";kind="text/plain"
            elif value==seed:data=b'<html><a href="/user-center">User Center</a><a href="/product">Product</a></html>';kind="text/html"
            elif value==private:raise bulk.Redirect("302","/members?rollback_url=/user-center")
            elif value==product:raise bulk.Redirect("301","/public-product")
            elif value==final:data=b'<html><a href="/docs/redirect-fixture.pdf">Manual</a></html>';kind="text/html"
            elif value==pdf_url:data=pdf();kind="application/pdf"
            elif value.endswith("/sitemap.xml"):raise bulk.NotFound("fixture 404")
            else:raise AssertionError("Unexpected request "+value)
            target.write_bytes(data);os.chown(target,worker.pw_uid,worker.pw_gid);target.chmod(0o400)
            return kind
        with patch.object(bulk,"raw",side_effect=redirect_raw):
            for _ in range(5):assert bulk.work(p)
        j=p.STATE["bulk_jobs"][req["id"]]
        assert j["status"]=="complete_with_errors" and j["imported"]==1 and j["skipped"]==1,j
        assert private in requests and final in requests and pdf_url in requests
        assert not any("/members" in v for v in requests)
        assert len(list((p.ROOT/"REDIRECTTEST").rglob("*.pdf")))==1
        print("LOGIN REDIRECT ISOLATION / PUBLIC REDIRECT / PDF INGESTION: PASS",flush=True)
        # V6 observes a JS-dependent public catalog and runs the browser adapter
        # before draining a long ordinary HTML queue. Real browser is separately
        # exercised by smoke_download_adapters.py.
        import download_adapters as adapters
        import document_pipeline_admin as admin
        p.STATE["bulk_engine"]=6
        reportdir=p.CONTROL/"bulk-reports";reportdir.mkdir(mode=0o750);os.chown(reportdir,0,gid)
        seed="https://example.org/dynamic-catalog";link="https://example.org/docs/v6.pdf"
        req=bulk.request({"action":"bulk_create","url":seed,"brand":"V6TEST","mode":"auto","confirmed":True})
        (p.CONTROL/"requests"/("bulk-"+req["id"]+".json")).write_text(json.dumps(req));bulk.submit(p)
        calls=[]
        def v6raw(value,host,target,run,maximum):
            calls.append(value)
            if value.endswith("/robots.txt"):data=b"User-agent: *\nAllow: /\n";kind="text/plain"
            elif value==seed:data=b'<html><a href="/news">News</a><script>fetch("/public.json")</script></html>';kind="text/html"
            elif value==link:data=pdf();kind="application/pdf"
            else:raise bulk.NotFound("fixture 404")
            target.write_bytes(data);os.chown(target,worker.pw_uid,worker.pw_gid);target.chmod(0o400)
            return kind
        def v6adapter(current,j,tool,url,folder,run,robot):
            assert tool=="playwright" and url==seed,(tool,url)
            calls.append("ADAPTER:"+tool)
            return {"status":"complete","links":[link]}
        with patch.object(bulk,"raw",side_effect=v6raw),patch.object(adapters,"execute",side_effect=v6adapter),patch.object(bulk.intel,"resource_budget",return_value=(8,"Normal")):
            assert bulk.work_batch(p)>=3
        j=p.STATE["bulk_jobs"][req["id"]]
        assert j["imported"]==1 and j["analysis"]["preferred_adapter"]=="playwright",j
        assert calls.index("ADAPTER:playwright")<calls.index("https://example.org/news"),calls
        assert calls.count("https://example.org/robots.txt")==1,calls
        assert j["report_count"]>=3 and not j.get("report_error"),j
        with patch.object(admin,"CONTROL",p.CONTROL):
            report=admin.handle({"action":"bulk_report","id":j["id"],"offset":0})
            assert report["total"]==j["report_count"]
            assert any(e["outcome"]=="imported" for e in report["events"])
            try:admin.handle({"action":"bulk_report","id":"../escape","offset":0})
            except ValueError:pass
            else:raise AssertionError("Report accepted invalid ID")
        assert len(list((p.ROOT/"V6TEST").rglob("*.pdf")))==1
        print("V6 EARLY TOOL SELECTION / BATCH / REPORT / REAL PDF INGESTION: PASS",flush=True)
        # V6.8: synthetic remote range responses, actual cache and PDF tools.
        # Force one small chunk per timer tick, then reload the saved state to
        # exercise restart recovery without touching the production service.
        import download_range as ranges
        seed="https://example.org/docs/adaptive-fixture.pdf"
        req=bulk.request({"action":"bulk_create","url":seed,"brand":"ADAPTIVETEST","mode":"auto","confirmed":True})
        (p.CONTROL/"requests"/("bulk-"+req["id"]+".json")).write_text(json.dumps(req))
        bulk.submit(p)
        data=pdf();tag='"adaptive-v1"';calls=[]
        def adaptive_raw(value,host,target,run,maximum):
            assert host=="example.org"
            if value.endswith("/robots.txt"):
                target.write_bytes(b"User-agent: *\nAllow: /\n")
                return "text/plain"
            assert value==seed
            raise bulk.TransportRetry("TIMEOUT",host,"Fixture direct timeout","Fixture fallback")
        def adaptive_request(self,first,last,validator=None):
            assert self.url==seed
            assert validator is None if first==last==0 else validator==tag
            calls.append((first,last))
            target=self.folder/"range-response"
            target.write_bytes(data[first:last+1])
            self.j["bytes"]+=last-first+1
            return target,len(data),tag,"application/pdf"
        with patch.object(bulk,"raw",side_effect=adaptive_raw),patch.object(ranges.Transfer,"request",adaptive_request),patch.object(ranges,"ADAPTIVE_MIN",128),patch.object(ranges,"ADAPTIVE_MAX",256),patch.object(ranges,"ADAPTIVE_REQUESTS",2):
            assert bulk.work(p)
            j=p.STATE["bulk_jobs"][req["id"]]
            assert j["status"]=="retry" and j["queue"][0]["tries"]==1,j
            j["due"]=0
            assert bulk.work(p)
            assert j["status"]=="waiting" and j["transfer_progress"]["verified_bytes"]==128,j
            assert j["queue"][0]["adaptive"] and not j["imported"],j
            assert not list((p.ROOT/"ADAPTIVETEST").rglob("*.pdf"))
            cache=ranges.cache_path(p,j,"adaptive-v1:"+seed)[1]
            assert cache.is_dir()
            assert (cache/"prefix.part").read_bytes()==data[:128]
            # Explicit crash suffix is discarded only after the committed hash verifies.
            with (cache/"prefix.part").open("ab") as f:f.write(b"uncommitted")
            p.STATE=p.read(p.VAULT/"state.json")
            j=p.STATE["bulk_jobs"][req["id"]]
            for _ in range(10):
                if j["status"]=="complete":break
                j["due"]=0
                assert bulk.work(p)
            assert j["status"]=="complete" and j["imported"]==1,j
            assert calls.count((0,127))==1,calls
            assert not cache.exists() and "transfer_progress" not in j
        files=list((p.ROOT/"ADAPTIVETEST").rglob("*.pdf"))
        assert len(files)==1 and files[0].read_bytes()==data
        print("V68 ADAPTIVE RANGE / RESTART RESUME / REAL PDF INGESTION: PASS",flush=True)
        # V6.8.1: reproduce SUPUMOTOR index busy with actual PDF tools,
        # durable cache, restart state reload and a single acquisition.
        seed="https://example.org/docs/staging-fixture.pdf"
        req=bulk.request({"action":"bulk_create","url":seed,"brand":"STAGINGTEST","mode":"direct","confirmed":True})
        (p.CONTROL/"requests"/("bulk-"+req["id"]+".json")).write_text(json.dumps(req));bulk.submit(p)
        calls=[];data=pdf()
        def staging_raw(value,host,target,run,maximum):
            calls.append(value)
            if value.endswith("/robots.txt"):target.write_bytes(b"User-agent: *\nAllow: /\n");return "text/plain"
            assert value==seed
            target.write_bytes(data);os.chown(target,worker.pw_uid,worker.pw_gid);target.chmod(0o400)
            return "application/pdf"
        with patch.object(bulk,"raw",side_effect=staging_raw),patch.object(p,"publish_new",side_effect=p.Busy("Index worker active")):
            assert bulk.work(p)
        j=p.STATE["bulk_jobs"][req["id"]]
        assert j["status"]=="waiting" and j["imported"]==0 and j["bytes"]==len(data),j
        cache=bulk.staged_path(p,j,j["queue"][0])[1]
        assert (cache/"complete.pdf").read_bytes()==data
        assert not list((p.ROOT/"STAGINGTEST").rglob("*.pdf"))
        p.STATE=p.read(p.VAULT/"state.json")
        j=p.STATE["bulk_jobs"][req["id"]];j["due"]=0
        with patch.object(bulk,"raw",side_effect=AssertionError("Network used during staged import")):
            assert bulk.work(p)
        assert j["status"]=="complete" and j["imported"]==1 and j["bytes"]==len(data),j
        assert j["last_item"]["method"]=="STAGED_PDF" and j["last_item"]["bytes"]==0,j
        assert calls.count(seed)==1 and not cache.exists()
        files=list((p.ROOT/"STAGINGTEST").rglob("*.pdf"))
        assert len(files)==1 and files[0].read_bytes()==data
        print("V681 COMPLETE STAGING / INDEX BUSY / RESTART / ZERO REDOWNLOAD: PASS",flush=True)
        # Actual qpdf rewrite/render on an isolated PDF. Inject the observed
        # warning class (the vendor's actual 68-page audit is separate evidence).
        source=root/"v61-original.pdf";source.write_bytes(pdf());sha=h.digest(source)
        rel="V61TEST/legacy.html/test.png.pdf";key=p.ident(rel,sha)
        p.backup_original(key,source,sha)
        p.mark(key,rel,"REVIEW","OTHER_QPDF_WARNING fixture",backup=True,sha=sha,origin="bulk",url="https://example.org/docs/GC6930A%20manual.pdf")
        with patch.object(admin,"CONTROL",p.CONTROL):
            try:admin.handle({"action":"publish_candidate","id":key,"confirmed":True})
            except ValueError:pass
            else:raise AssertionError("Unaudited publication accepted")
            admin.handle({"action":"retry","id":key,"confirmed":True})
            assert p.request_one()
            assert p.STATE["records"][key]["status"]=="RETRY_BULK"
            real_check=h.check
            def warning(path,run):
                result=real_check(path,run)
                if path.name=="original.pdf" and result.returncode==0:
                    return subprocess.CompletedProcess([],3,result.stdout,b"WARNING: object has offset 0\nWARNING: expected endobj\n")
                return result
            with patch.object(h,"check",side_effect=warning),patch.object(bulk.intel,"resource_budget",return_value=(8,"Normal")):
                assert p.process_bulk_archive()
            row=p.STATE["records"][key]
            assert row["candidate_equivalent"] and row["status"]=="REVIEW",row
            assert row["publish_path"]=="V61TEST/GC6930A/GC6930A manual.pdf",row
            assert not (p.ROOT/row["publish_path"]).exists()
            assert h.digest(p.VAULT/"originals"/(key+".pdf"))==sha
            admin.handle({"action":"publish_candidate","id":key,"confirmed":True})
            assert p.request_one()
            assert row["status"]=="IMPORTED",row
            assert h.digest(p.ROOT/row["publish_path"])==row["candidate_sha"]
            assert h.digest(p.VAULT/"originals"/(key+".pdf"))==sha
        print("V61 ARCHIVE AUDIT / EXPLICIT PUBLICATION / ORIGINAL RETAINED: PASS",flush=True)
        # Same real QPDF rewrite, extraction and rendering; opt-in automatic
        # audit never publishes, never schedules a second automatic attempt.
        rel="V65TEST/legacy.html/test.png.pdf";key=p.ident(rel,sha)
        p.backup_original(key,source,sha)
        p.mark(key,rel,"REVIEW","OTHER_QPDF_WARNING: fixture",backup=True,sha=sha,origin="bulk",url="https://example.org/docs/GC6930A%20manual.pdf")
        with patch.object(h,"check",side_effect=warning),patch.object(bulk.intel,"resource_budget",return_value=(8,"Normal")):
            assert not p.process_auto_archive({})
            assert p.process_auto_archive({"auto_archive_audit":True})
            row=p.STATE["records"][key]
            assert row["status"]=="REVIEW" and row["auto_audit_state"]=="passed" and row["candidate_equivalent"],row
            assert not (p.ROOT/row["publish_path"]).exists()
            assert h.digest(p.VAULT/"originals"/(key+".pdf"))==sha
            assert not p.auto_audit_eligible(key,row)
        print("V65 OPT-IN AUTO ARCHIVE AUDIT / NO PUBLICATION / ORIGINAL RETAINED: PASS",flush=True)
        with patch.object(admin,"CONTROL",p.CONTROL):
            admin.handle({"action":"publish_candidate","id":key,"confirmed":True})
            assert p.request_one()
            assert row["status"]=="IMPORTED",row
            assert h.digest(p.ROOT/row["publish_path"])==row["candidate_sha"]
            assert h.digest(p.VAULT/"originals"/(key+".pdf"))==sha
        print("V65 AUTO AUDIT CANDIDATE / EXPLICIT PUBLICATION: PASS",flush=True)
    print("ISOLATED SYSTEMD SMOKE: PASS",flush=True)

if __name__=="__main__":main()
