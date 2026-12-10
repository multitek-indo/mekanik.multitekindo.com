#!/usr/bin/env python3
"""Linux read-only, bounded PNG rendering of indexed, approved pages."""
import os
from contextlib import closing
from io import BytesIO
import subprocess
import sys
from pathlib import Path
from manual_index import DEFAULT_DB, connect_read, root_path, resolve, signature, ID

def watermark(raw, cover=False):
    # Footer is appended outside the source image; a subtle diagonal mark is
    # composited onto full-size pages. Never modify the original PDF.
    from PIL import Image, ImageDraw, ImageFont
    with Image.open(BytesIO(raw)) as source:
        if source.width < 16 or source.height < 16 or source.width*source.height > 7000000:
            raise ValueError("Invalid image dimensions")
        page = source.convert("RGB")
    w, h = page.size
    if w < 16 or h < 16 or w*h > 7000000:
        raise ValueError("Invalid image dimensions")
    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    def font(size):
        return ImageFont.truetype(font_path, size)
    if not cover:
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        size = max(12, min(100, w//24))
        label = "MULTITEK • multitekindo.com"
        textfont = font(size)
        stamp = Image.new("RGBA", (max(1, int(textfont.getlength(label))+20), size*2), (0,0,0,0))
        ImageDraw.Draw(stamp).text((10, 0), label, font=textfont, fill=(25, 88, 115, 32))
        stamp = stamp.rotate(28, expand=True, resample=Image.Resampling.BICUBIC)
        for fraction in (.30, .72):
            overlay.alpha_composite(stamp, ((w-stamp.width)//2, int(h*fraction)-stamp.height//2))
        page = Image.alpha_composite(page.convert("RGBA"), overlay).convert("RGB")
    size = max(9, min(45, w//27))
    while size > 8 and font(size).getlength("MULTITEK | multitekindo.com") > w-10:
        size -= 1
    footer = max(22, size*2)
    out = Image.new("RGB", (w,h+footer), "white")
    out.paste(page,(0,0))
    draw = ImageDraw.Draw(out)
    draw.rectangle((0,h,w,h+footer),fill=(237,246,249))
    draw.text((w//2,h+footer//2),"MULTITEK | multitekindo.com",font=font(size),fill=(23,79,102),anchor="mm")
    buf=BytesIO()
    out.save(buf,format="PNG",compress_level=3)
    data=buf.getvalue()
    if len(data)>15*1024*1024:
        raise ValueError("Image too large")
    return data

def render(doc_id, page, root, db, cover=False):
    if not ID.fullmatch(doc_id) or not 1 <= page <= 5000:
        raise ValueError("Invalid page")
    with closing(connect_read(db)) as c:
        row = c.execute("SELECT pages FROM docs WHERE id=?", (doc_id,)).fetchone()
        if not row or page > row["pages"]:
            raise ValueError("Page unavailable")
        rec = resolve(c, root, doc_id)
    fd = os.open(rec["path"], os.O_RDONLY | os.O_NOFOLLOW)
    try:
        expected = (rec["bytes"], rec["mtime"], rec["dev"], rec["ino"])
        if signature(os.fstat(fd)) != expected:
            raise ValueError("PDF changed")
        # Pass an already verified descriptor, not a user-supplied path.
        result = subprocess.run(
            ["pdftoppm", "-f", str(page), "-l", str(page), "-scale-to", "360" if cover else "2400",
             "-singlefile", f"/proc/self/fd/{fd}"],
            pass_fds=(fd,), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            check=True, timeout=22)
        if signature(os.fstat(fd)) != expected:
            raise ValueError("PDF changed")
        # Raw RGB PPM avoids intermediate PNG compression; 2400px bounds RGB bytes.
        if not result.stdout.startswith(b"P6\n") or len(result.stdout) > 2400*2400*3+4096:
            raise RuntimeError("Invalid render")
        return watermark(result.stdout, cover)
    finally:
        os.close(fd)

if __name__ == "__main__":
    try:
        if len(sys.argv) not in (3,4) or (len(sys.argv)==4 and sys.argv[3]!="cover"):
            raise ValueError("Expected id and page")
        sys.stdout.buffer.write(render(
            sys.argv[1], int(sys.argv[2]), root_path(os.environ.get("MTK_MANUAL_ROOT")),
            Path(os.environ.get("MTK_INDEX_DB", str(DEFAULT_DB))), len(sys.argv)==4))
    except (ValueError, FileNotFoundError):
        sys.exit(2)
    except Exception:
        sys.exit(1)
