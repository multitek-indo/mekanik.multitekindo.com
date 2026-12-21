"""Extract a bounded, verified page for local translation. Never accept a path."""
from contextlib import closing
import csv
import io
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

import manual_index as m
from page_highlight import page_dimensions
from multilingual_terms import GROUPS

LOCALES = ("id", "en", "zh-Hans", "ja", "th", "fil", "vi")
LIMIT = 8 * 1024 * 1024


def layout(lines, width, height):
    blocks = []
    for words in lines:
        if not words:
            continue
        text = " ".join(w[0] for w in words).strip()
        text = re.sub(r"(?<=[一-鿿]) +(?=[一-鿿])", "", text)
        if not text:
            continue
        x, y = min(w[1] for w in words), min(w[2] for w in words)
        r, b = max(w[3] for w in words), max(w[4] for w in words)
        box = [round(min(1., max(0., n)), 6) for n in
               (x/width, y/height, r/width, b/height)]
        if box[0] >= box[2] or box[1] >= box[3]:
            continue
        blocks.append({"text": text, "bbox": box})
    return blocks


def digital(raw, dimensions):
    if len(raw) > LIMIT:
        raise ValueError("Layout too large")
    lines = []
    for line in ET.fromstring(raw).findall(".//{*}line"):
        row = []
        for word in line.findall("{*}word"):
            xy = [float(word.attrib[k]) for k in ("xMin", "yMin", "xMax", "yMax")]
            if all(math.isfinite(z) for z in xy):
                row.append(("".join(word.itertext()), *xy))
        # Poppler sometimes splits Chinese and adjacent Latin codes into separate flows.
        if row and lines and lines[-1]:
            prev, first = lines[-1][-1], row[0]
            h = min(prev[4]-prev[2], first[4]-first[2])
            if abs(first[2]-prev[2]) < h*.22 and 0 <= first[1]-prev[3] <= h*.95:
                lines[-1].extend(row)
                continue
        lines.append(row)
    return layout(lines, *dimensions)


def scanned(raw, width, height, *, confidence=False):
    if len(raw) > LIMIT:
        raise ValueError("OCR too large")
    rows, scores = {}, []
    for word in csv.DictReader(io.StringIO(raw.decode("utf-8", "replace")),
                               delimiter="\t", quoting=csv.QUOTE_NONE):
        if word["level"] != "5" or not (word["text"] or "").strip():
            continue
        scores.append(float(word["conf"]))
        x, y, w, h = (int(word[k]) for k in ("left", "top", "width", "height"))
        key = tuple(word[k] for k in ("block_num", "par_num", "line_num"))
        rows.setdefault(key, []).append((word["text"], x, y, x+w, y+h))
    blocks = layout(rows.values(), width, height)
    uncertain = not scores or min(scores) < 60
    if confidence:
        return blocks, uncertain, sum(scores)/max(1, len(scores))
    return blocks, uncertain


def languages(installed, script, config, hint):
    candidates = config.split(":")[-1].split("+")
    han = "chi_tra" if "chi_tra" in candidates and "chi_tra" in installed else "chi_sim"
    if re.search(r"[ぁ-ヿ]", hint):
        script = "Japanese"
    elif re.search(r"[一-鿿]", hint) and script != "Japanese":
        script = "Han"
    elif re.search(r"[ก-๛]", hint):
        script = "Thai"
    if script in ("Han", "Japanese", "Thai", "Katakana", "Hiragana"):
        pref = {"Han": han, "Thai": "tha"}.get(script, "jpn")
        if pref not in installed:
            raise ValueError("OCR pack missing")
        packs = [pref, "eng"]
    elif script == "Latin":
        packs = [x for x in candidates if x in ("ind", "fil", "vie")] + ["eng"]
    else:
        # Short scans often have no OSD result. Prefer Chinese + English on this portal.
        packs = [x for x in candidates if x in ("chi_sim", "chi_tra", "jpn", "tha")] + [han, "eng"]
    chosen = [x for x in dict.fromkeys(packs) if x in installed][:2]
    if not chosen:
        raise ValueError("OCR unavailable")
    return "+".join(chosen)


def ocr(run, config, hint):
    from PIL import Image
    image = run(["pdftoppm"], ["-scale-to", "1900", "-png", "-singlefile"], 8)
    with Image.open(io.BytesIO(image)) as img:
        width, height = img.size
    installed = set(run(["tesseract", "--list-langs"], None, 3).decode().splitlines())
    script = ""
    if "osd" in installed:
        try:
            info = run(["tesseract", "stdin", "stdout", "--psm", "0"], None, 4, image)
            match = re.search(rb"Script: (\w+)", info)
            if match:
                script = match[1].decode()
        except subprocess.SubprocessError:
            pass
    lang = languages(installed, script, config, hint)
    def recognize(psm, seconds):
        tsv = run(["tesseract", "stdin", "stdout", "-l", lang, "--psm", psm, "tsv"],
                  None, seconds, image)
        return scanned(tsv, width, height, confidence=True)

    blocks, uncertain, score = recognize("3", 11)
    # Sparse lists can be read as figures by automatic segmentation. Retry once,
    # keeping the first pass if the second drops a detected number or code.
    if not blocks or (uncertain and score < 72 and len(blocks) <= 40):
        try:
            alt, low, other = recognize("6", 7)
            def numbers(items):
                return re.findall(r"\d+", " ".join(b["text"] for b in items))
            def codes(items):
                return m.codes(" ".join(b["text"] for b in items))
            if alt and (not blocks or (other > score+5 and numbers(alt)==numbers(blocks)
                                       and codes(alt)==codes(blocks))):
                return alt, low
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return blocks, uncertain


def extract(doc, page, sha, target, force, root, db):
    if not m.ID.fullmatch(doc) or not m.ID.fullmatch(sha) or target not in LOCALES or not 1 <= page <= 5000:
        raise ValueError("Bad page")
    with closing(m.connect_read(db)) as conn:
        record = m.resolve(conn, root, doc)
        if sha != record["sha"] or page > record["pages"]:
            raise ValueError("Stale page")
        config = conn.execute("SELECT config FROM docs WHERE id=?", (doc,)).fetchone()[0]
    fd = os.open(record["path"], os.O_RDONLY | os.O_NOFOLLOW)
    expected = tuple(record[k] for k in ("bytes", "mtime", "dev", "ino"))
    try:
        def run(cmd, options, timeout, raw=None):
            args = list(cmd)
            if options is not None:
                args += ["-f", str(page), "-l", str(page), *options, f"/proc/self/fd/{fd}"]
                if args[0] == "pdftotext":
                    args.append("-")
            return subprocess.run(args, pass_fds=(fd,) if options is not None else (),
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  input=raw, check=True, timeout=timeout).stdout
        if m.signature(os.fstat(fd)) != expected:
            raise ValueError("Source changed")
        method, uncertain, blocks = "pdf-text", False, []
        try:
            dims = page_dimensions(run(["pdfinfo"], [], 4))
            blocks = digital(run(["pdftotext"], ["-bbox-layout", "-enc", "UTF-8"], 6), dims)
        except (ValueError, KeyError, subprocess.SubprocessError, ET.ParseError):
            pass
        hint = " ".join(b["text"] for b in blocks)
        if force or sum(c.isalpha() for c in hint) < 2 or "\ufffd" in hint:
            try:
                found, uncertain = ocr(run, config or "", hint)
                if found or force:
                    blocks, method = found, "ocr"
            except (OSError, ValueError, subprocess.SubprocessError):
                if force or not blocks:
                    raise
                uncertain = True
        if m.signature(os.fstat(fd)) != expected:
            raise ValueError("Source changed")
        if not blocks or len(blocks) > 180 or sum(len(b["text"]) for b in blocks) > 7200:
            raise OverflowError("No readable layout or outside budget")
        # Curated terms are applied to entire labels only, never substrings of instructions.
        terms = {s.casefold(): row[LOCALES.index(target)] for row in GROUPS for s in row}
        for block in blocks:
            term = terms.get(block["text"].casefold())
            if term:
                block["term"] = term
        return {"blocks": blocks, "method": method, "uncertain": uncertain}
    finally:
        os.close(fd)


if __name__ == "__main__":
    try:
        _, doc, page, sha, target, mode = sys.argv
        m.emit(extract(doc, int(page), sha, target, mode == "ocr",
                       m.root_path(os.environ.get("MTK_MANUAL_ROOT")),
                       Path(os.environ.get("MTK_INDEX_DB", str(m.DEFAULT_DB)))))
    except OverflowError:
        sys.exit(3)
    except (ValueError, FileNotFoundError):
        sys.exit(2)
    except Exception:
        sys.exit(1)
