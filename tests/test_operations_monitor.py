import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import operations_monitor as o

class OperationsMonitorTests(unittest.TestCase):
    def test_jack_current_run_not_old_summary(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);(base/"files").mkdir()
            (base/"files/a.PDF").write_bytes(b"pdf")
            (base/"files/b.pdf.part").write_bytes(b"partial")
            (base/"summary.json").write_text('{"downloaded":100}')
            log=base/"run.log";log.write_text("[104/148] A4F-Q\nexisting_valid A4F-Q/a.pdf\n")
            x=o.jack_status(base)
            self.assertEqual((x["count"],x["model"],x["total"],x["state"]),(1,104,148,"recent_log"))
            self.assertNotIn("summary",x)
            with log.open("a") as f:f.write('SUMMARY {"downloaded":1,"failed":1}\nOriginal PDFs and production index unchanged.\n')
            self.assertEqual(o.jack_status(base)["state"],"finished_with_issues")
    def test_cache_counts_only_entries(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/("a"*64+".bin")).write_bytes(b"1234")
            (p/"other.bin").write_bytes(b"ignored")
            (p/("b"*64+".bin")).symlink_to(p/("a"*64+".bin"))
            self.assertEqual(o.count_files(p,"cache"),{"available":True,"count":1,"bytes":4})

    def test_prerender_status_is_fresh_and_bounded(self):
        import time
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); f=p/"prerender-status.json"
            self.assertFalse(o.prerender_status(p)["available"])
            f.write_text(json.dumps({"state":"paused","reason":"incremental_building","processed":2,"total":10,"updated_at":int(time.time())}))
            self.assertEqual(o.prerender_status(p)["reason"],"incremental_building")
            f.write_text(json.dumps({"state":"running","updated_at":int(time.time())-100}))
            self.assertTrue(o.prerender_status(p)["stale"])
            f.write_text("x"*4097)
            self.assertFalse(o.prerender_status(p)["available"])
