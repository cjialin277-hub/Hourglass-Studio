"""Stage 2 orchestration faults. Run from the source with optional packaged Resources.

Only production and free-space reads are substituted. The candidate selects,
orders, counts, stops and writes its own summaries in disposable test folders.
"""
from collections import namedtuple
from itertools import product
from pathlib import Path
from unittest.mock import patch
import json
import sys
import tempfile
import unittest
import uuid

BASE = Path(__file__).resolve().parents[1]
RUNS = BASE.parent / "recheck138" / "batchtests"
RUNS.mkdir(parents=True, exist_ok=True)
source = BASE / "executor"
if len(sys.argv) > 1 and sys.argv[1].endswith("Resources"):
    source = Path(sys.argv.pop(1)).resolve()
sys.path.insert(0, str(source))
import conductor
import providers

Usage = namedtuple("Usage", ("total", "used", "free"))
GIB = 1 << 30
TOPICS = ["主题" + str(i) for i in range(1, 12)]


class Faults(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=RUNS)
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        conductor.pipeline.init(self.root)

    def series(self, expected, *, topics=TOPICS, outcomes=(), space=None, failed=None):
        calls, batches, made = [], [], []
        request = dict(op="batch", topics=list(topics), recipe={}, count=4)

        def fake_produce(root, topic, recipe, batch):
            calls.append(topic["title"])
            batches.append(batch)
            index = len(calls) - 1
            outcome = outcomes[index] if index < len(outcomes) else (0, 5)
            if isinstance(outcome, Exception):
                raise outcome
            fallback, total = outcome
            ident = uuid.uuid4().hex
            folder = root / "Films" / ident
            folder.mkdir(parents=True)
            film = dict(id=ident, title=topic["title"], state="awaiting_human", total=total,
                        fallback=fallback, duration=5., batch=batch, path=str(folder / "film.mp4"),
                        folder=str(folder))
            made.append(film)
            return film

        def fake_space(root):
            free = 8*GIB if space is None else space[min(len(calls), len(space)-1)]
            return Usage(16*GIB, 16*GIB-free, free)

        with patch.object(conductor, "produce", fake_produce), patch.object(conductor.shutil, "disk_usage", fake_space):
            result = conductor.batch(self.root, request)
        self.assertEqual(calls, list(expected))
        self.assertIs(type(result["complete"]), int)
        self.assertEqual(result["complete"], len(made))
        self.assertLessEqual(len(made), 4)
        self.assertEqual([x["id"] for x in result["films"]], [x["id"] for x in made])
        self.assertEqual([x["fallback"] for x in result["films"]], [x["fallback"] for x in made])
        self.assertTrue(all(x["state"] == "awaiting_human" for x in result["films"]))
        key = result["batch"]
        self.assertTrue(uuid.UUID(key).int)
        self.assertEqual(batches, [key] * len(calls))
        self.assertIsInstance(result["reason"], str)
        if len(made) < 4:
            self.assertTrue(result["reason"].strip())
        self.assertEqual(result["target"], 4)
        self.assertGreaterEqual(result["seconds"], 0)
        self.assertIn(str(len(made)) + "/4", result["summary"])
        self.assertIn(result["reason"], result["summary"])
        report = self.root / ("batch-" + key + ".json")
        self.assertEqual(json.loads(report.read_text()), result)
        if failed is not None:
            failures = result["skipped"]
            self.assertEqual(len(failures), failed)
            self.assertEqual([(x["title"], x["kind"]) for x in failures],
                             [(calls[i], type(x).__name__) for i, x in enumerate(outcomes[:len(calls)])
                              if isinstance(x, Exception) and not isinstance(x, providers.Fatal)])
        json.dumps(result, ensure_ascii=False, allow_nan=False)
        return result

    def test_mixed_input_dedup_and_stop_at_four(self):
        topics = [None, 12, {}, "", "\t ", "�", "？", "[deleted]", "已删帖", {"deleted": True, "title": "跳过"},
                  {"title": "甲", "id": "one"}, {"title": "重复源", "id": "one"}, "甲！",
                  {"description": "乙"}, {"title": "  丙 "}, "丁", "越限"]
        self.series("甲乙丙丁", topics=topics, failed=0)

    def test_readable_description_after_invalid_title(self):
        sources = [{"title":"�", "description":"芯片"},
                   {"title":"...", "summary":"算力"},
                   {"title":"", "body":"制程"},
                   {"title":"   ", "intro":"光刻"},
                   {"title":"越限"}]
        self.series(["芯片","算力","制程","光刻"], topics=sources, failed=0)

    def test_recover_first_and_keep_four(self):
        result = self.series(TOPICS[:5], outcomes=[RuntimeError("首条失败")], failed=1)
        self.assertEqual([r["title"] for r in result["films"]], TOPICS[1:5])

    def test_last_failure_gets_replacement(self):
        self.series(TOPICS[:5], outcomes=[(0, 1)]*3+[ValueError("第四条异常")], failed=1)

    def test_pool_exhausted_reports_actual_counts(self):
        self.series(TOPICS[:3], topics=TOPICS[:3],
                    outcomes=[TimeoutError("单片超时"), (1, 5), RuntimeError("损坏")], failed=2)

    def test_only_bad_sources(self):
        self.series([], topics=[{}, "�", "", "[]", "deleted", {"description":"[deleted]"}, {"deleted": True, "title":"已撤销"}], failed=0)

    def test_stops_on_auth_even_after_success(self):
        for code in (401, 403):
            with self.subTest(code=code):
                result = self.series(TOPICS[:2], outcomes=[(0, 5), providers.Fatal("HTTP " + str(code))])
                self.assertIn(str(code), result["reason"])

    def test_invalid_count_never_begins_production(self):
        with patch.object(conductor, "produce") as producer:
            for count in (True, 4.8, "4", 0, 5, -3, None):
                with self.subTest(count=count), self.assertRaises(ValueError):
                    conductor.batch(self.root, dict(op="batch", count=count, topics=TOPICS, recipe={}))
            producer.assert_not_called()

    def test_auth_failure_on_first_prevents_replacement(self):
        result = self.series(TOPICS[:1], outcomes=[providers.Fatal("HTTP 401")])
        self.assertIn("401", result["reason"])

    def test_insufficient_space_before_first(self):
        self.assertIn("磁盘", self.series([], space=[GIB-1])["reason"])

    def test_space_checked_again_for_each_item(self):
        self.series(TOPICS[:1], space=[8 * GIB, 200_000_000])

    def test_space_at_one_gib_permitted(self):
        self.series(TOPICS[:4], space=[GIB], failed=0)

    def test_two_consecutive_degraded_items_stop(self):
        self.series(TOPICS[:2], outcomes=[(61, 100), (2, 3)], failed=0)

    def test_sixty_percent_exactly_does_not_stop_or_extend_streak(self):
        self.series(TOPICS[:4], outcomes=[(4, 5), (3, 5), (61, 100), (0, 1)], failed=0)
        self.series(TOPICS[:4], outcomes=[(3, 5)]*4, failed=0)

    def test_streak_resets_on_healthy_item(self):
        self.series(TOPICS[:4], outcomes=[(5, 5), (0, 5), (4, 5), (1, 5)], failed=0)

    def test_exhaustive_streak_boundaries(self):
        # Every order of below, at and just above 60 percent for four films.
        for levels in product([59, 60, 61], repeat=4):
            stop = next((i + 1 for i in range(1,4) if min(levels[i-1:i+1])>60),4)
            with self.subTest(fallback_percent=levels):
                self.series(TOPICS[:stop], outcomes=[(i, 100) for i in levels], failed=0)

    def test_exhaustive_item_failures(self):
        for failures in product([False, True], repeat=4):
            failed = sum(failures)
            ops = [RuntimeError("孤立故障") if fail else (0,1) for fail in failures]
            with self.subTest(failures=failures):
                self.series(TOPICS[:4 + failed], outcomes=ops, failed=failed)

    def test_late_fatal_outranks_first_local_error(self):
        # Real production code and ThreadPoolExecutor in a private module copy.
        # Removing the local renderer creates a prompt ordinary error in shot 1.
        # The two busy provider workers return a terminal response 350 ms later.
        # A replacement title or any subsequent shot would be visible in the log.
        import subprocess
        modules = self.root / "Resources"
        modules.mkdir()
        for name in ("production", "conductor", "providers", "pipeline", "stage_webkit", "media"):
            file = name + ".py"
            (modules / file).write_bytes((source / file).read_bytes())
        fixture = self.root / "offline-provider"
        fixture.write_text("""#!/usr/bin/python3 -I
from pathlib import Path
import json, sys, time
title=json.loads(sys.argv[sys.argv.index('--param')+1])['prompt']
with Path(__file__).with_name('received').open('a') as out:
    out.write(title+'\\n')
time.sleep(.35)
print(json.dumps({'success':False,'code':401}))
""")
        fixture.chmod(0o700)
        env = dict(ORYN_ISOLATED_PATH='1',HOME=str(self.root), CFFIXED_USER_HOME=str(self.root), PATH="/usr/bin:/bin",
                   TMPDIR=str(self.root), LANG="en_US.UTF-8", ORYN_PROVIDER_FIXTURE=str(fixture))
        def invoke(task):
            process = subprocess.run(["/usr/bin/python3","-IBu",modules/"production.py",self.root,"--job"],
                                     input=json.dumps(task)+"\n",text=True,capture_output=True,
                                     timeout=35,env=env,cwd=self.root,check=True)
            return json.loads(process.stdout)

        first = dict(title="离线错误", shots=[dict(track="card", line="第一镜画面缺失。")])
        before = invoke(dict(op="produce", topics=[first], recipe={}))
        self.assertEqual(before.get("kind"), "FileNotFoundError", before)
        other = [dict(track="video", line="镜头测试。", visual="shot"+str(i)) for i in range(2,10)]
        mixed = dict(title="先普通故障再认证失败", shots=first["shots"]+other)
        follow = dict(title="不应启动的后续选题", shots=other[3:])
        response = invoke(dict(op="batch", count=4, topics=[mixed,follow], recipe={"videoModel":"fixture"}))
        self.assertTrue(response["ok"],response)
        report = response["value"]
        self.assertEqual(report["complete"],0)
        self.assertEqual(report["skipped"],[])
        self.assertIn("账号",report["reason"])
        self.assertEqual(sorted((self.root/"received").read_text().splitlines()),["shot2","shot3"])
        rows=[r for r in conductor.pipeline.list_jobs(self.root) if r["batch"]==report["batch"]]
        self.assertEqual([(r["title"],r["state"]) for r in rows],[(mixed["title"],"failed")])

    def test_next_pool_after_title_edit_and_approval(self):
        a = self.series(TOPICS[:4], failed=0)
        for i,row in enumerate(a["films"]):
            conductor.pipeline.save(self.root,dict(row,topicKey=conductor.topic_key(row["title"]),state="approved" if i==0 else row["state"]))
        conductor.pipeline.save(self.root,dict(id=a["films"][0]["id"],title="改名"))
        b = self.series(TOPICS[4:8], failed=0)
        self.assertEqual(b["alreadyMade"],4)
        self.assertNotEqual(a["batch"], b["batch"])


if __name__=="__main__":
    unittest.main(verbosity=2)
