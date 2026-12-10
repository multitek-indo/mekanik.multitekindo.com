#!/usr/bin/env python3
"""Return only matched word geometry for an approved, verified page."""
import csv
from contextlib import closing
from io import BytesIO, StringIO
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET
import manual_index as m

MAX_BOXES=160

def tokens(text):
    value=unicodedata.normalize("NFKC",text).casefold()
    value="".join(x for x in unicodedata.normalize("NFD",value) if unicodedata.category(x)!="Mn")
    return re.findall(r"[^\W_]+",value)

def find_boxes(lines,q,width,height):
    if not all(math.isfinite(x) and x>0 for x in (width,height)):
        return []
    _,is_code=m.match_query(q)
    term_set=set(tokens(q)[:12])
    target=None
    if is_code:
        code=m.CODE.fullmatch(unicodedata.normalize("NFKC",q).strip())
        target=m.normalized(code.group(1)+code.group(2))
    boxes=[]
    for line in lines:
        i=0
        while i<len(line):
            n=0
            if is_code:
                # Exact code, including split printed forms such as E - 07.
                for count in range(1,min(4,len(line)-i)+1):
                    text=" ".join(w[0] for w in line[i:i+count])
                    # The matched code must actually begin in the first
                    # selected word and end in the last selected word.
                    # Otherwise "E007 E - 07" could highlight E007 too.
                    first_end=len(line[i][0])
                    last_start=len(text)-len(line[i+count-1][0])
                    if any(x.start()<first_end and x.end()>last_start and m.normalized(x.group(1)+x.group(2))==target for x in m.CODE.finditer(text)):
                        n=count
                        break
            elif term_set.intersection(tokens(line[i][0])):
                n=1
            if not n:
                i+=1
                continue
            selected=line[i:i+n]
            x0=max(0,min(w[1] for w in selected));y0=max(0,min(w[2] for w in selected))
            x1=min(width,max(w[3] for w in selected));y1=min(height,max(w[4] for w in selected))
            if x1>x0 and y1>y0 and all(math.isfinite(x) for x in (x0,y0,x1,y1)):
                boxes.append([round(x0/width,6),round(y0/height,6),round(x1/width,6),round(y1/height,6)])
                if len(boxes)>=MAX_BOXES:return boxes
            i+=n
    return boxes

def page_dimensions(raw):
    """MediaBox dimensions in displayed orientation (Poppler raster default)."""
    text=raw.decode("utf-8",errors="replace")
    size=re.search(r"^Page(?:[ \t]+\d+)?[ \t]+size:[ \t]+([0-9.]+)[ \t]+x[ \t]+([0-9.]+)[ \t]+pts",text,re.M)
    rotate=re.search(r"^Page(?:[ \t]+\d+)?[ \t]+rot:[ \t]+(-?\d+)",text,re.M)
    if not size or not rotate:raise ValueError("Page orientation unavailable")
    w,h=map(float,size.groups())
    if not all(math.isfinite(x) and x>0 for x in (w,h)):raise ValueError("Invalid page size")
    rot=int(rotate.group(1))%360
    if rot not in (0,90,180,270):raise ValueError("Unsupported rotation")
    return (h,w) if rot in (90,270) else (w,h)

def parse_bbox(raw,q,dimensions=None):
    if len(raw)>8*1024*1024:raise ValueError("Page layout too large")
    root=ET.fromstring(raw)
    page=next(iter(root.iter("{*}page")),None)
    if page is None:return {"boxes":[],"ratio":0,"method":"unavailable"}
    width,height=dimensions or (float(page.attrib["width"]),float(page.attrib["height"]))
    lines=[]
    for line in page.iter("{*}line"):
        words=[]
        for w in line.iter("{*}word"):
            text="".join(w.itertext())
            try:coords=[float(w.attrib[k]) for k in ("xMin","yMin","xMax","yMax")]
            except (ValueError,KeyError):continue
            if text and all(math.isfinite(v) for v in coords):words.append((text,*coords))
        if words:lines.append(words)
    return {"boxes":find_boxes(lines,q,width,height),"ratio":height/width if width>0 and height>0 else 0,"method":"text"}

def parse_tsv(raw,q,width,height):
    if len(raw)>8*1024*1024:raise ValueError("OCR layout too large")
    lines={}
    for row in csv.DictReader(StringIO(raw.decode("utf-8",errors="replace")),delimiter="\t"):
        try:
            if row["level"]!="5" or not row["text"].strip() or float(row["conf"])<25:continue
            x,y,w,h=(int(row[k]) for k in ("left","top","width","height"))
            key=tuple(row[k] for k in ("block_num","par_num","line_num"))
            if w>0 and h>0:lines.setdefault(key,[]).append((row["text"],x,y,x+w,y+h))
        except (ValueError,TypeError,KeyError,AttributeError):continue
    return {"boxes":find_boxes(lines.values(),q,width,height),"ratio":height/width,"method":"ocr"}

def highlight(doc_id,page,q,root,db):
    if not m.ID.fullmatch(doc_id) or not 1<=page<=5000 or not q.strip() or len(q)>100:
        raise ValueError("Invalid request")
    match,_=m.match_query(q)
    with closing(m.connect_read(db)) as c:
        doc=c.execute("SELECT pages,config FROM docs WHERE id=?",(doc_id,)).fetchone()
        if not doc or page>doc["pages"]:raise ValueError("Page unavailable")
        # No layout extraction for arbitrary nonmatching pages.
        found=c.execute("SELECT 1 FROM page_fts WHERE page_fts MATCH ? AND doc_id=? AND CAST(page AS INTEGER)=? LIMIT 1",(match,doc_id,page)).fetchone()
        rec=m.resolve(c,root,doc_id)
        config=doc["config"]
    if not found:return {"boxes":[],"ratio":0,"method":"unavailable"}
    fd=os.open(rec["path"],os.O_RDONLY|os.O_NOFOLLOW)
    expected=(rec["bytes"],rec["mtime"],rec["dev"],rec["ino"])
    try:
        if m.signature(os.fstat(fd))!=expected:raise ValueError("PDF changed")
        source=f"/proc/self/fd/{fd}"
        def run(args,timeout,raw=None,pass_fds=()):
            result=subprocess.run(args,input=raw,pass_fds=pass_fds,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True,timeout=timeout)
            return result.stdout
        try:
            raw=run(["pdftotext","-f",str(page),"-l",str(page),"-bbox-layout",source,"-"],5,pass_fds=(fd,))
            info=run(["pdfinfo","-f",str(page),"-l",str(page),source],4,pass_fds=(fd,))
            data=parse_bbox(raw,q,page_dimensions(info))
        except (ValueError,ET.ParseError,subprocess.SubprocessError,OSError):
            data={"boxes":[],"ratio":0,"method":"unavailable"}
        if not data["boxes"]:
            try:
                from PIL import Image
                raw=run(["pdftoppm","-f",str(page),"-l",str(page),"-scale-to","1800","-png","-singlefile",source],8,pass_fds=(fd,))
                with Image.open(BytesIO(raw)) as img:width,height=img.size
                lang=str(config).split(":")[-1]
                if not re.fullmatch(r"[a-z_]{2,12}(?:\+[a-z_]{2,12}){0,4}",lang):lang="eng"
                tsv=run(["tesseract","stdin","stdout","-l",lang,"--psm","3","tsv"],13,raw=raw)
                data=parse_tsv(tsv,q,width,height)
            except (ValueError,subprocess.SubprocessError,OSError):
                pass
        if m.signature(os.fstat(fd))!=expected:raise ValueError("PDF changed")
        if not data["boxes"]:data={"boxes":[],"ratio":0,"method":"unavailable"}
        return data
    finally:os.close(fd)

if __name__=="__main__":
    try:
        if len(sys.argv)!=4:raise ValueError("Expected id page keyword")
        m.emit(highlight(sys.argv[1],int(sys.argv[2]),sys.argv[3],m.root_path(os.environ.get("MTK_MANUAL_ROOT")),Path(os.environ.get("MTK_INDEX_DB",str(m.DEFAULT_DB)))))
    except (ValueError,FileNotFoundError):sys.exit(2)
    except Exception:sys.exit(1)
