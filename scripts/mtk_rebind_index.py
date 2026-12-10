#!/usr/bin/env python3
"""Offline migration helper for Mechanic Hub v0.7.4. Never edits input DB/PDFs.
Run as mekanik, with source files frozen. Output must be a new file.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import tempfile
from contextlib import closing

HEX = re.compile(r'[a-f0-9]{64}\Z')
BLOCKED = {'software', 'private', 'restricted', 'firmware', 'eeprom', '.git'}

def check(ok, message):
    if not ok:
        raise ValueError(message)

def signature(s):
    return (s.st_size, str(s.st_mtime_ns), str(s.st_dev), str(s.st_ino))

def approved_manifest(path):
    raw = path.read_bytes()
    obj = json.loads(raw)
    check(obj.get('schema') == 1 and isinstance(obj.get('documents'), list), 'Invalid manifest')
    approved = {}
    for row in obj['documents']:
        if row.get('approved') is True:
            rel, sha = row.get('path'), row.get('sha256')
            check(isinstance(rel, str) and isinstance(sha, str) and HEX.fullmatch(sha) and rel not in approved, 'Invalid approval row')
            approved[rel] = sha
    check(approved, 'No approved PDFs')
    return approved, hashlib.sha256(raw).hexdigest()

def verify_pdf(root, rel, expected):
    check(isinstance(rel,str) and '\\' not in rel, 'Invalid relative path')
    p = Path(rel)
    check(not p.is_absolute() and p.parts and p.suffix.lower() == '.pdf' and all(not x.startswith('.') and x.casefold() not in BLOCKED for x in p.parts), 'Invalid PDF path: '+rel)
    f = root
    for part in p.parts:
        f = f / part
        check(not f.is_symlink(), 'Symlink rejected: '+rel)
    check(f.resolve(strict=True).is_relative_to(root), 'Outside root: '+rel)
    fd = os.open(f, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as src:
        before = os.fstat(src.fileno())
        check(stat.S_ISREG(before.st_mode), 'Not regular PDF: '+rel)
        check(src.read(5) == b'%PDF-', 'Invalid PDF header: '+rel)
        src.seek(0)
        h = hashlib.sha256()
        for block in iter(lambda: src.read(1024*1024), b''):
            h.update(block)
        sig = signature(before)
        check(h.hexdigest() == expected, 'SHA-256 mismatch: '+rel)
        check(signature(os.fstat(src.fileno())) == sig and signature(f.stat()) == sig, 'File changed: '+rel)
    return sig

def rebind(source, output, root, manifest):
    source = source.resolve(strict=True)
    root = root.resolve(strict=True)
    output = output.absolute()
    check(source.is_file() and root.is_dir(), 'Missing DB/root')
    check(not output.exists() and not output.is_symlink(), 'Output already exists')
    check(not output.parent.resolve().is_relative_to(root), 'Output must be outside PDF root')
    check(not any(Path(str(source)+s).exists() for s in ('-wal','-shm','-journal')), 'Input DB has sidecars; stop writers and obtain a clean SQLite snapshot')
    approved, fingerprint = approved_manifest(manifest)
    fd, name = tempfile.mkstemp(prefix='.rebind-', dir=output.parent)
    os.close(fd)
    tmp = Path(name)
    try:
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(tmp)) as c:
            check(src.execute('PRAGMA quick_check').fetchone()[0]=='ok', 'Input SQLite integrity failure')
            src.backup(c)
            c.execute('PRAGMA journal_mode=DELETE')
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            check({'docs','page_fts'} <= tables, 'Not a manual index')
            docs = c.execute('SELECT id,rel,sha,bytes FROM docs').fetchall()
            bulk = c.execute('SELECT rel,bytes FROM bulk_done').fetchall() if 'bulk_done' in tables else []
            inc = c.execute('SELECT rel,sha,bytes FROM incremental_done').fetchall() if 'incremental_done' in tables else []
            check(('bulk_done' in tables)==('bulk_meta' in tables), 'Incomplete bulk metadata')
            if 'bulk_meta' in tables:
                meta=dict(c.execute('SELECT key,value FROM bulk_meta'))
                check(meta.get('format')=='bulk-v1' and meta.get('manifest_sha256')==fingerprint, 'Bulk manifest differs')
            inc_hash = {r[0]:r[1] for r in inc}
            for rel,sha,_ in inc:
                check(isinstance(sha,str) and HEX.fullmatch(sha) and (rel not in approved or approved[rel]==sha), 'Invalid incremental ledger: '+rel)
            wanted = {}
            def register(rel,sha,size):
                check(isinstance(sha,str) and HEX.fullmatch(sha), 'Unknown approved hash: '+rel)
                check(rel not in wanted or wanted[rel]==(sha,size), 'Conflicting metadata: '+rel)
                wanted[rel]=(sha,size)
            for ident,rel,sha,size in docs:
                check(ident==hashlib.sha256(rel.encode('utf-8')).hexdigest(), 'Unexpected doc ID: '+rel)
                check(sha==approved.get(rel,inc_hash.get(rel)), 'Document not in original approvals: '+rel)
                register(rel,sha,size)
            for rel,size in bulk:
                register(rel,approved.get(rel),size)
            for rel,sha,size in inc:
                register(rel,sha,size)
            sigs={}
            for i,(rel,(sha,size)) in enumerate(wanted.items(),1):
                sig=verify_pdf(root,rel,sha)
                check(sig[0]==size, 'Size mismatch: '+rel)
                sigs[rel]=sig
                if i%100==0: print(f'Verified {i}/{len(wanted)}',flush=True)
            with c:
                for table,rows in [('docs',[(r[1],) for r in docs]),('bulk_done',bulk),('incremental_done',inc)]:
                    if table in tables:
                        c.executemany(f'UPDATE {table} SET bytes=?,mtime=?,dev=?,ino=? WHERE rel=?', [(*sigs[r[0]],r[0]) for r in rows])
                if 'bulk_meta' in tables:
                    c.executemany('UPDATE bulk_meta SET value=? WHERE key=?',[(str(root),'root'),(str(root.stat().st_dev),'root_dev'),(str(root.stat().st_ino),'root_ino')])
                check(c.execute('PRAGMA quick_check').fetchone()[0]=='ok','Output SQLite integrity failure')
            # Ensure all verified identities are still current after the transaction.
            for rel,sig in sigs.items():
                check(signature((root/rel).stat())==sig, 'File changed during verification: '+rel)
        # Hard link refuses accidental overwrite and publishes only completed copy.
        os.chmod(tmp,0o600)
        os.link(tmp,output)
        print(json.dumps({'status':'verified_copy','documents':len(docs),'bulk_done':len(bulk),'incremental_done':len(inc),'verified_paths':len(sigs),'output':str(output)}))
    finally:
        tmp.unlink(missing_ok=True)
        for suffix in ('-journal','-wal','-shm'):
            Path(str(tmp)+suffix).unlink(missing_ok=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--root',required=True,type=Path)
    p.add_argument('--manifest',required=True,type=Path)
    a=p.parse_args()
    os.umask(0o077)
    try: rebind(a.input,a.output,a.root,a.manifest)
    except (ValueError,OSError,sqlite3.Error,KeyError,TypeError) as e:
        p.exit(1,f'ABORT: {e}\n')
