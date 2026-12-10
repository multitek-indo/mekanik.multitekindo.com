"""Return only published document metadata; never expose filesystem paths."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import manual_index as m

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--id",required=True)
    args=p.parse_args()
    with closing(m.connect_read(Path(os.environ.get("MTK_INDEX_DB",str(m.DEFAULT_DB))))) as c:
        if not m.ID.fullmatch(args.id):
            m.emit({"document":None});return
        row=c.execute("SELECT * FROM docs WHERE id=?",(args.id,)).fetchone()
        if not row:
            m.emit({"document":None});return
        try:
            m.resolve(c,m.root_path(os.environ.get("MTK_MANUAL_ROOT")),args.id)
        except (ValueError,OSError):
            m.emit({"document":None});return
        m.emit({"document":m.public_doc(row)})
if __name__=="__main__":
    main()
