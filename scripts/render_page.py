#!/usr/bin/env python3
"""Linux read-only, bounded PNG rendering of indexed, approved pages."""
import os
import subprocess
import sys
from pathlib import Path
from manual_index import DEFAULT_DB, connect_read, root_path, resolve, signature, ID

def render(doc_id, page, root, db, cover=False):
    if not ID.fullmatch(doc_id) or not 1 <= page <= 5000:
        raise ValueError("Invalid page")
    with connect_read(db) as c:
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
             "-png", "-singlefile", f"/proc/self/fd/{fd}"],
            pass_fds=(fd,), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            check=True, timeout=22)
        if signature(os.fstat(fd)) != expected:
            raise ValueError("PDF changed")
        if not result.stdout.startswith(b"\x89PNG\r\n\x1a\n") or len(result.stdout) > 15 * 1024 * 1024:
            raise RuntimeError("Invalid render")
        return result.stdout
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
