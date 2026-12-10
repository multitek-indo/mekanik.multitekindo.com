"""Admin-only classification and member accounts; original indexes remain read-only."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import tempfile
import threading
import unicodedata

LOCK=threading.Lock()
ID=re.compile(r"[a-f0-9]{64}")
USER=re.compile(r"[a-z0-9][a-z0-9_.-]{2,39}")
EMPTY={"schema":1,"lock_incomplete":True,"keywords":[],"checked":{},"matches":[],"manual":[],"covers":[],"verified_incomplete":[]}

def load(path,default):
    if not path.exists():
        return json.loads(json.dumps(default))
    data=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data,dict) or data.get("schema")!=1:
        raise ValueError("Invalid access file")
    return data

def save(path,data):
    fd,name=tempfile.mkstemp(prefix=".access-",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as out:
            json.dump(data,out,ensure_ascii=False,separators=(",",":"))
            out.flush()
            os.fsync(out.fileno())
        os.replace(name,path)
        fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try: os.fsync(fd)
        finally: os.close(fd)
    finally:
        Path(name).unlink(missing_ok=True)

def words(value):
    return re.findall(r"[^\W_]+",unicodedata.normalize("NFKC",value).casefold())

def keywords(values):
    if not isinstance(values,list) or len(values)>40:
        raise ValueError("Maximum 40 keywords")
    result=[]
    for value in values:
        if not isinstance(value,str) or len(value)>80 or not words(value):
            raise ValueError("Invalid keyword")
        k=" ".join(words(value))
        if k not in result: result.append(k)
    return result

def open_index(path):
    c=sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=3)
    c.row_factory=sqlite3.Row
    return c

def identity(row):
    return [row[k] for k in ("brand","model","title","pages","missing","config")]

def key(row):
    return row["id"]+":"+row["sha"]

def is_checked(policy,row):
    entry=policy["checked"].get(key(row))
    ident=identity(row)
    # Older policies have a single six-element identity. New policies retain
    # all distinct identities for the same document/hash across OCR snapshots.
    return entry==ident or (isinstance(entry,list) and ident in entry)

def matching_metadata(row,terms):
    hay=" "+" ".join(words(" ".join(row[k] for k in ("brand","model","title"))))+" "
    return any(" "+term+" " in hay for term in terms)

def classify(policy,paths,terms):
    checked={}
    matches=set()
    for path in paths:
        if not path.is_file(): continue
        with closing(open_index(path)) as c:
            c.execute("BEGIN")
            rows=c.execute("SELECT id,sha,brand,model,title,pages,missing,config FROM docs").fetchall()
            found=set()
            if terms:
                # Exact FTS tokens / phrases; no wildcard or arbitrary SQL.
                expr=" OR ".join('body:"'+term+'"' for term in terms)
                found={r[0] for r in c.execute("SELECT DISTINCT doc_id FROM page_fts WHERE page_fts MATCH ?",(expr,))}
            for row in rows:
                revisions=checked.setdefault(key(row),[])
                ident=identity(row)
                if ident not in revisions:revisions.append(ident)
                if row["id"] in found or matching_metadata(row,terms):
                    matches.add(row["sha"])
    return {**policy,"keywords":terms,"checked":checked,"matches":sorted(matches)}

def lock_incomplete(policy):
    # Missing or malformed policy values retain the safer default.
    return policy.get("lock_incomplete",True) is not False

def protection_disabled(policy):
    # Only an explicitly saved empty keyword list disables access restrictions.
    # Legacy or missing policies remain fail-closed until the admin saves.
    return policy.get("enabled") is False and policy.get("keywords")==[] and policy.get("matches")==[]

def reasons(policy,row):
    if protection_disabled(policy):return []
    sha=row["sha"];why=[]
    if not is_checked(policy,row):why.append("Belum diklasifikasi")
    if sha in policy["matches"]:why.append("Keyword")
    if sha in policy["manual"]:why.append("Manual")
    if lock_incomplete(policy) and row["missing"] and key(row) not in policy["verified_incomplete"]:why.append("OCR kosong/parsial")
    return why

def handle(live,stage,work,action,data):
    policy_path=live.with_name("document-access.json")
    account_path=live.with_name("member-accounts.json")
    if not isinstance(data,dict):raise ValueError("Invalid request")
    with LOCK:
        policy=load(policy_path,EMPTY)
        accounts=load(account_path,{"schema":1,"users":{}})
        sources={"live":live,"stage":stage,"work":work}
        incremental_stage=live.with_name("incremental-stage.sqlite")
        # Only a complete incremental snapshot may be classified or manually reviewed.
        job_path=live.with_name("incremental-job.json")
        try:
            job=json.loads(job_path.read_text())
            if job.get("status") in ("ready","publish_requested") and incremental_stage.is_file():
                sources["incremental"]=incremental_stage
        except (OSError,ValueError,AttributeError):
            pass
        if action=="list":
            source=data.get("source","live")
            q=data.get("q","")
            offset=data.get("offset",0)
            mode=data.get("mode","all")
            if source not in sources or not isinstance(q,str) or len(q)>160 or type(offset)!=int or not 0<=offset<=1000000 or mode not in ("all","locked","public"):
                raise ValueError("Invalid filter")
            path=sources[source];rows=[]
            if path.is_file():
                with closing(open_index(path)) as c:
                    rows=c.execute("SELECT id,sha,brand,model,title,pages,missing,config FROM docs ORDER BY brand,model,title").fetchall()
            result=[];locked=0;filtered=0;incomplete=0;reason_counts={"Belum diklasifikasi":0,"Keyword":0,"Manual":0,"OCR kosong/parsial":0}
            for row in rows:
                why=reasons(policy,row)
                locked+=bool(why)
                incomplete+=bool(row["missing"])
                for reason in why:reason_counts[reason]+=1
                if q.casefold() not in " ".join(row[k] for k in ("brand","model","title")).casefold() or (mode=="locked" and not why) or (mode=="public" and why):continue
                if offset<=filtered<offset+50:result.append({**dict(row),"reasons":why,"cover":row["sha"] in policy["covers"]})
                filtered+=1
            return {"initialized":policy_path.is_file(),"keywords":policy["keywords"],"enabled":not protection_disabled(policy),"lock_incomplete":lock_incomplete(policy),"incomplete":incomplete,"total":len(rows),"locked":locked,"public":len(rows)-locked,"reason_counts":reason_counts,"filtered":filtered,"rows":result,"sources":{k:p.is_file() for k,p in sources.items()},"users":[{"username":k,"active":v["active"]} for k,v in sorted(accounts["users"].items())]}
        if data.get("confirmed") is not True:raise ValueError("Confirmation required")
        if action=="classify":
            terms=keywords(data.get("keywords"))
            strict=data.get("lock_incomplete",lock_incomplete(policy))
            if type(strict) is not bool:raise ValueError("Invalid incomplete OCR policy")
            # Finished staging and currently committed checkpoint rows can be examined
            # without modifying the running index or its approved manifest.
            if not terms:
                # Explicit admin action: suspend all sensitivity locks, including
                # saved manual and incomplete OCR locks. Keep them for reactivation.
                policy={**policy,"enabled":False,"keywords":[],"matches":[],"checked":{},"lock_incomplete":strict}
                save(policy_path,policy)
                return {"enabled":False,"checked":0,"matched_hashes":0}
            if not any(p.is_file() for p in sources.values()):raise ValueError("No index available")
            policy=classify(policy,list(sources.values()),terms)
            policy["enabled"]=True
            policy["lock_incomplete"]=strict
            save(policy_path,policy)
            return {"enabled":True,"checked":sum(len(revs) for revs in policy["checked"].values()),"matched_hashes":len(policy["matches"])}
        if action=="document":
            ident,sha,source=data.get("id",""),data.get("sha",""),data.get("source","")
            if not isinstance(ident,str) or not isinstance(sha,str) or not ID.fullmatch(ident) or not ID.fullmatch(sha) or source not in sources:
                raise ValueError("Invalid document")
            with closing(open_index(sources[source])) as c:
                row=c.execute("SELECT id,sha,brand,model,title,pages,missing,config FROM docs WHERE id=? AND sha=?",(ident,sha)).fetchone()
            if not row:raise ValueError("Document changed; reload")
            op=data.get("operation")
            mapping={"lock":("manual",sha,True),"unlock":("manual",sha,False),"cover_allow":("covers",sha,True),"cover_hide":("covers",sha,False),"ocr_reviewed":("verified_incomplete",key(row),True),"ocr_unreview":("verified_incomplete",key(row),False)}
            if op not in mapping:raise ValueError("Invalid operation")
            field,value,add=mapping[op]
            values=set(policy[field])
            if add:values.add(value)
            else:values.discard(value)
            policy[field]=sorted(values)
            save(policy_path,policy)
            return {"saved":True}
        if action=="account":
            username=data.get("username","")
            op=data.get("operation")
            if not isinstance(username,str) or not USER.fullmatch(username) or op not in ("create","reset","enable","disable","delete"):
                raise ValueError("Invalid username or action")
            users=accounts["users"]
            if op=="create" and (username in users or len(users)>=1000):raise ValueError("Account exists or limit reached")
            if op!="create" and username not in users:raise ValueError("Unknown account")
            if op in ("create","reset"):
                password=data.get("password")
                if not isinstance(password,str) or not 12<=len(password)<=128 or len(password.encode("utf-8"))>512:
                    raise ValueError("Password must contain 12–128 characters")
                salt=secrets.token_bytes(16)
                hashed=hashlib.scrypt(password.encode("utf-8"),salt=salt,n=16384,r=8,p=1,dklen=32)
                users[username]={"salt":salt.hex(),"hash":hashed.hex(),"active":True if op=="create" else users[username]["active"],"version":secrets.token_hex(16)}
            elif op=="delete":del users[username]
            else:
                users[username]["active"]=op=="enable"
                users[username]["version"]=secrets.token_hex(16)
            save(account_path,accounts)
            return {"saved":True}
        raise ValueError("Unknown action")

def prepare_public_search(c,live):
    """Connection-local allowlist, constructed before FTS result limits."""
    if os.environ.get("MTK_PUBLIC_SEARCH")!="1":return
    policy=load(live.with_name("document-access.json"),EMPTY)
    if protection_disabled(policy):return
    c.execute("PRAGMA temp_store=MEMORY")
    c.execute("CREATE TEMP TABLE mtk_public_docs(id TEXT PRIMARY KEY)")
    matches=set(policy["matches"]);manual=set(policy["manual"]);verified=set(policy["verified_incomplete"])
    allowed=[]
    for row in c.execute("SELECT id,sha,brand,model,title,pages,missing,config FROM docs"):
        if is_checked(policy,row) and row["sha"] not in matches and row["sha"] not in manual and (not lock_incomplete(policy) or not row["missing"] or key(row) in verified):
            allowed.append((row["id"],))
    c.executemany("INSERT INTO mtk_public_docs VALUES(?)",allowed)

def public_filter(c):
    return bool(c.execute("SELECT 1 FROM sqlite_temp_master WHERE type='table' AND name='mtk_public_docs'").fetchone())
