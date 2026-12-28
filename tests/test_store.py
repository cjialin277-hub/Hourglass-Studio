"""Offline storage regression, synthetic outputs only. Never opens the installed application's directory."""
from concurrent.futures import ThreadPoolExecutor
import contextlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "executor"
sys.path.insert(0, str(SOURCE))
import pipeline


class Store(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.db = self.home / pipeline.DATABASE
        self.project = self.home / "AgentTeams/demo.json"

    def legacy(self):
        self.project.parent.mkdir()
        self.project.write_text(json.dumps(dict(jobs=[dict(status="running")], room=[], voice="demo")))
        self.db.parent.mkdir(parents=True)
        with contextlib.closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executescript("""
                CREATE TABLE orders(id);
                CREATE TABLE relays(id);
                CREATE TABLE lanes(owner);
                INSERT INTO lanes VALUES('hg');
            """)
        order = self.db.parent.parent / "old/orders/demo/a"
        order.mkdir(parents=True)
        (order / "ticket.json").write_text(json.dumps(dict(title="旧片", final=dict(file="cut-a.mp4", seconds=3))))
        (order / "cut-a.mp4").write_bytes(b"mock. original clone media tested separately")

    def test_archive(self):
        self.legacy()
        old = self.db.read_bytes()
        self.assertRaises(RuntimeError, pipeline.init, self.home)
        report = pipeline.migrate(self.home)
        self.assertEqual(report["clearedRunning"], 1)
        self.assertEqual((self.home / pipeline.COLD / "control/jobs.sqlite3").read_bytes(), old)
        self.assertEqual(json.loads(self.project.read_bytes()), dict(voice="demo", jobs=[], room=[]))
        history, = pipeline.list_jobs(self.home)
        self.assertEqual(history["state"], "history")
        self.assertTrue(Path(history["path"]).is_file())
        self.assertRaises(PermissionError, pipeline.save, self.home, dict(id=history["id"], title="改写旧片"))
        self.assertTrue(pipeline.migrate(self.home)["alreadyMigrated"])
        new = pipeline.save(self.home, dict(id="new", title="旧片", state="drafting"))
        self.assertEqual(new["title"], "旧片")
        self.assertEqual(len(pipeline.list_jobs(self.home)), 2)

    def test_older_cut_uses_its_own_duration(self):
        self.legacy()
        folder = self.db.parent.parent / "old/orders/demo/a"
        movie = folder / "cut-earlier.mp4"
        movie.write_bytes(b"synthetic fixture")
        (folder / "cut-earlier.mp4.json").write_text(json.dumps(dict(
            final=dict(file=movie.name, seconds=2.5, ids=["voice", "poster"]))))
        self.assertEqual(pipeline.migrate(self.home)["history"], 2)
        old, = [row for row in pipeline.list_jobs(self.home) if not row["latest"]]
        self.assertEqual(old["duration"], 2.5)
        self.assertEqual(old["total"], 2)

    def test_rollback_on_error(self):
        self.legacy()
        db, team = self.db.read_bytes(), self.project.read_bytes()
        replace = os.replace
        def interrupted(src, dst):
            if dst == self.db.parent and src.parent.name.startswith(".oryn-build-"):
                raise OSError("injected disk error")
            replace(src, dst)
        with patch.object(os, "replace", interrupted):
            self.assertRaisesRegex(OSError, "injected", pipeline.migrate, self.home)
        self.assertEqual(self.db.read_bytes(), db)
        self.assertEqual(self.project.read_bytes(), team)
        self.assertEqual(pipeline.migrate(self.home)["history"], 1)

    def test_crash_after_swapping_files(self):
        self.legacy()
        code = """
import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import pipeline
replace=os.replace
def crash(src,dst):
    replace(src,dst)
    if dst.name=='control' and src.parent.name.startswith('.oryn-build-'):
        os._exit(78)
os.replace=crash
pipeline.migrate(Path(sys.argv[2]))
"""
        result = subprocess.run([sys.executable, "-IB", "-c", code, SOURCE, self.home])
        self.assertEqual(result.returncode, 78)
        self.assertRaises(RuntimeError, pipeline.init, self.home)
        self.assertEqual(pipeline.migrate(self.home)["clearedRunning"], 1)

    def test_paths(self):
        self.legacy()
        forbidden = self.home / "other"
        forbidden.mkdir()
        link = self.home / "VidMuse/Production/foreign"
        link.symlink_to(forbidden)
        self.assertRaises(ValueError, pipeline.init, link)
        linked = self.db.with_name("jobs.sqlite3-wal")
        linked.symlink_to(self.project)
        self.assertRaises(ValueError, pipeline.migrate, self.home)
        linked.unlink()
        os.link(self.db, forbidden / "clone")
        self.assertRaises(ValueError, pipeline.migrate, self.home)

    def test_read_never_writes_and_summary_limits(self):
        self.assertEqual(pipeline.list_jobs(self.home), [])
        self.assertFalse(self.db.exists())
        pipeline.init(self.home)
        pipeline.save(self.home, dict(id="a", state="drafting"))
        pipeline.save(self.home, dict(id="a", state="producing", total=3))
        self.assertRaises(ValueError, pipeline.save, self.home, dict(id="a", shots=[{}]))
        self.assertRaises(ValueError, pipeline.save, self.home, dict(id="a", title="a"*5000))
        self.assertRaises(ValueError, pipeline.save, self.home, dict(id="a", folder=str(self.home.parent)))
        self.assertRaises(ValueError, pipeline.migrate, self.home)
        with contextlib.closing(pipeline._open(self.db,"ro")) as db:
            self.assertEqual(db.execute("PRAGMA query_only").fetchone(), (1,))
            self.assertEqual(db.execute("PRAGMA busy_timeout").fetchone(), (2000,))
            self.assertEqual(db.execute("SELECT writes FROM films").fetchone(), (2,))
        def stamps():
            return {i.name: i.stat().st_mtime_ns for i in self.db.parent.iterdir()}
        before = stamps()
        self.assertEqual(pipeline.get(self.home, "a")["total"], 3)
        self.assertEqual(pipeline.get(self.home, "none"), {})
        self.assertEqual(stamps(), before)

    def test_concurrent_access(self):
        pipeline.init(self.home)
        pipeline.save(self.home, dict(id="a", state="drafting"))
        def trial(i):
            start = time.perf_counter()
            if i % 4:
                job = pipeline.get(self.home, "a")
            else:
                job = pipeline.save(self.home, dict(id="a", title=str(i)))
            self.assertEqual(job["state"], "drafting")
            return (time.perf_counter() - start) * 1000
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(trial, range(1200)))
        with contextlib.closing(pipeline._open(self.db, "ro")) as db:
            self.assertEqual(db.execute("SELECT writes FROM films").fetchone(), (301,))
        for mode, write in [("Read", False), ("Save", True)]:
            values = sorted(x for i,x in enumerate(results) if bool(i % 4) != write)
            print(mode, len(values), "p95/max ms", round(values[int(0.95 * len(values))], 3), round(values[-1], 3))


if __name__ == "__main__":
    unittest.main()
