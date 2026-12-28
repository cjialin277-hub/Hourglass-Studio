"""Exercise real pipe workers on a fresh offline database. Accept [Oryn.app] [metrics.json] [baseline.app]."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
import signal
import statistics
import subprocess as sp
import sys
import tempfile
import time
import unittest

MODULE = Path(__file__).resolve().parents[1] / "executor"
if len(sys.argv) > 1 and sys.argv[1].endswith(".app"):
    MODULE = Path(sys.argv.pop(1)).resolve() / "Contents/Resources"
OUTPUT = Path(sys.argv.pop(1)) if len(sys.argv) > 1 and sys.argv[1].endswith(".json") else None
WORKER = MODULE / "production.py"
BASELINE = None
if len(sys.argv) > 1 and sys.argv[1].endswith(".app"):
    BASELINE = Path(sys.argv.pop(1)).resolve() / "Contents/Resources/production.py"
sys.path.insert(0, str(MODULE))
import pipeline

METRICS = {}


def stats(samples):
    return {"requests":len(samples),
            "p50_ms":round(statistics.median(samples), 3),
            "p95_ms":round(sorted(samples)[int(0.95 * len(samples))], 3),
            "max_ms":round(max(samples), 3)}


def receive(proc, value, ok=True):
    if isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False).encode()
    proc.stdin.write(value + b"\n")
    proc.stdin.flush()
    data = proc.stdout.readline()
    if not data:
        raise RuntimeError("worker closed unexpectedly")
    response = json.loads(data)
    if response.get("ok") != ok:
        raise AssertionError(response)
    return response.get("value")


class Worker(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve() / "workspace"
        self.env = {k:str(self.root.parent) for k in ["HOME","TMPDIR","CFFIXED_USER_HOME"]}
        self.env.update(PATH="/usr/bin:/bin", LANG="en_US.UTF-8")

    def launch(self, mode, wrapper="", script=WORKER):
        embedded = script.parent/"Python/bin/python3.11"
        args = [embedded,"-ISBu"] if embedded.is_file() else [sys.executable, "-IBu"]
        if wrapper:
            args += ["-c", wrapper]
        args += [script, self.root]
        if mode:
            args.append(mode)
        proc = sp.Popen(args, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE, env=self.env)
        def cleanup():
            if proc.poll() is None:
                try:
                    proc.stdin.close()
                    proc.wait(timeout=3)
                except (sp.TimeoutExpired, BrokenPipeError):
                    if proc.poll() is None:
                        if os.getpgid(proc.pid) == proc.pid:
                            os.killpg(proc.pid, signal.SIGKILL)
                        else:
                            proc.kill()
                        proc.wait(timeout=3)
            proc.stdout.close()
            proc.stderr.close()
            proc.stdin.close()
        self.addCleanup(cleanup)
        return proc

    def seed(self, count=1):
        pipeline.init(self.root)
        for i in range(count):
            ident = "id" + str(i)
            folder = self.root / "Films" / ident
            pipeline.save(self.root, dict(id=ident, title="测试" + str(i), state="awaiting_human",
                                          folder=str(folder), path=str(folder / "film.mp4"),
                                          duration=58.7, fallback=1, total=17, batch="a"))

    def test_cold_read_no_store_and_bad_lines(self):
        r = self.launch("--read")
        for value in [b"[1]", b"{", b"\xff", b"x"*(8 * 1024 * 1024 + 10), {},
                      {"op":"save"}, {"op":"produce"}, {"op":"batch"}, {"op":"unknown"}]:
            receive(r, value, False)
        self.assertEqual(receive(r, {"op":"list"}), [])
        self.assertEqual(receive(r, {"op":"get", "id":"missing"}), {})
        self.assertFalse(self.root.exists())
        self.assertEqual(os.getpgid(r.pid), r.pid)
        self.seed()
        def stamps():
            return {p.relative_to(self.root):p.stat().st_mtime_ns for p in self.root.rglob("*")}
        before = stamps()
        self.assertEqual(receive(r, {"op":"get", "id":"id0"})["title"], "测试0")
        with pipeline._open(self.root / pipeline.DATABASE, "ro") as read:
            self.assertEqual(read.execute("PRAGMA query_only").fetchone(), (1,))
            self.assertEqual(read.execute("PRAGMA busy_timeout").fetchone(), (2000,))
        read.close()
        self.assertEqual(before, stamps())
        r.stdin.close()
        self.assertEqual(r.wait(timeout=3), 0)

    def test_initial_and_permitted_edits(self):
        self.seed()
        w = self.launch("--write")
        receive(w, b"{", False)
        for action in [{"op":"save","title":"错","id":"none"},
                       {"op":"save","title":"错","id":"id0","state":"approved"},
                       {"op":"save","id":"id0","title":"  "},
                       {"op":"save","id":"id0","title":"无"*241},
                       {"op":"produce"}, {"op":"batch"}, {"op":"list"}]:
            receive(w, action, False)
        before = pipeline.get(self.root, "id0")
        row = receive(w, {"op":"save","title":"新标题","id":"id0"})
        self.assertEqual(row, dict(before, title="新标题"))
        self.assertEqual(pipeline.list_jobs(self.root), [row])
        for mode in ("--job", ""):
            r = self.launch(mode)
            self.assertEqual(receive(r, {"op":"list"}), [row])
            self.assertEqual(r.wait(timeout=3), 0)

    def test_term_forwards_to_group_and_provider(self):
        wrapper = """
import sys, pathlib, signal, os, subprocess, runpy, types
sys.argv = sys.argv[1:]
root = pathlib.Path(sys.argv[1])
root.mkdir()
def run(root, q):
    code = '''
import pathlib,signal,sys,time,os
p=pathlib.Path(sys.argv[1])
def received(*_):
    (p/"ended").touch()
    sys.exit(0)
signal.signal(signal.SIGTERM, received)
(p/"group").write_text(str(os.getpgrp()))
time.sleep(15)
'''
    subprocess.Popen([sys.executable,'-IB','-c',code,root], stdin=subprocess.DEVNULL)
    signal.pause()
sys.modules["conductor"]=types.SimpleNamespace(execute=run)
sys.modules["providers"]=types.SimpleNamespace(stop_children=lambda:(root/"stopped").touch())
runpy.run_path(sys.argv[0],run_name="__main__")
"""
        other = self.launch("--read")
        proc = self.launch("--job", wrapper)
        proc.stdin.write(b'{"op":"batch"}\n')
        proc.stdin.flush()
        def until(file):
            for _ in range(300):
                if (self.root / file).is_file():
                    return
                time.sleep(0.01)
            self.fail("timed out on " + file)
        until("group")
        self.assertEqual(int((self.root / "group").read_text()), proc.pid)
        proc.terminate()
        self.assertEqual(proc.wait(timeout=3), 143)
        until("ended")
        until("stopped")
        self.assertEqual(receive(other, {"op":"list"}), [])

    def test_latency_and_contention(self):
        self.seed(32)
        if BASELINE:
            old = []
            for _ in range(12):
                start = time.perf_counter_ns()
                p = self.launch("", script=BASELINE)
                self.assertEqual(len(receive(p, {"op":"list"})), 32)
                old.append((time.perf_counter_ns()-start) / 1e6)
                self.assertEqual(p.wait(timeout=3), 0)
            METRICS["baselineColdList"] = stats(old)
        cold = []
        for _ in range(12):
            start = time.perf_counter_ns()
            p = self.launch("")
            self.assertEqual(len(receive(p, {"op":"list"})), 32)
            cold.append((time.perf_counter_ns()-start) / 1e6)
            self.assertEqual(p.wait(timeout=3), 0)
        readers = [self.launch("--read") for _ in range(4)]
        writer = self.launch("--write")
        for p in readers:
            self.assertEqual(len(receive(p, {"op":"list"})), 32)
        receive(writer, {"op":"save","id":"id0","title":"预热"})
        normal = {"list":[], "get":[], "save":[]}
        for i in range(100):
            for mode, q, proc in [("save",dict(op="save",id="id0",title=str(i)),writer),
                                  ("list",dict(op="list"),readers[0]),
                                  ("get",dict(op="get",id="id0"),readers[0])]:
                start = time.perf_counter_ns()
                value = receive(proc, q)
                normal[mode].append((time.perf_counter_ns() - start) / 1e6)
                if mode == "get":
                    self.assertEqual(value["title"], str(i))
        METRICS["interactive"] = {k:stats(v) for k,v in normal.items()}
        def loop(mode, p):
            timings = []
            for i in range(250):
                request = dict(op=mode)
                if mode != "list":
                    request["id"] = "id0"
                if mode == "save":
                    request["title"] = "响应测试" + str(i)
                start = time.perf_counter_ns()
                result = receive(p, request)
                timings.append((time.perf_counter_ns()-start) / 1e6)
                if mode == "list":
                    self.assertEqual(len(result), 32)
                else:
                    self.assertEqual(result["id"], "id0")
            return timings
        with ThreadPoolExecutor(5) as pool:
            work = [pool.submit(loop, mode, p) for mode,p in
                    zip(("list","list","get","get","save"), readers + [writer])]
            a,b,c,d,e = [f.result() for f in work]
        self.assertEqual(pipeline.get(self.root, "id0")["title"], "响应测试249")
        METRICS.update(coldList=stats(cold),list=stats(a+b),get=stats(c+d),save=stats(e),
                       rows=32,activeWorkers=5,errors=0,
                       latency="ms from client encoding until decoded response; warm excludes process startup",
                       queryOnly=True)
        for mode in ("list","get","save"):
            self.assertLess(METRICS["interactive"][mode]["max_ms"], 40)
            self.assertLess(METRICS[mode]["p95_ms"], 40)


if __name__ == "__main__":
    run = unittest.main(verbosity=2,exit=False)
    if not run.result.wasSuccessful():
        raise SystemExit(1)
    METRICS.update(tests=run.result.testsRun,embedded=(MODULE/"Python/bin/python3.11").is_file())
    encoded = json.dumps(METRICS, indent=2)
    if OUTPUT:
        OUTPUT.write_text(encoded + "\n")
    print(encoded)
