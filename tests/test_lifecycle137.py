"""Disposable Build 137 storage tests. Only synthetic projects and account-free metadata."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import signal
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


class Lifecycle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = self.root / pipeline.DATABASE
        self.archive = self.root / pipeline.COLD
        self.recipe = self.root / pipeline.RECIPE

    def test_workspace(self):
        # Pure validation of macOS system aliases. All actual I/O stays below
        # the temporary test root chosen by the caller.
        for name in ("/tmp", "/var"):
            p = Path(name) / "isolated-test-oryn-137"
            self.assertEqual(pipeline.workspace(p), p.resolve())
        self.assertRaises(PermissionError, pipeline.workspace,
                          self.root / "Library/Application Support/Hourglass Studio/branch")
        self.assertRaises(ValueError, pipeline.workspace, self.root / "other/../bad")
        self.assertRaises(ValueError, pipeline.workspace, Path("relative"))
        target = self.root / "target"
        target.mkdir()
        link = self.root / "link"
        link.symlink_to(target)
        self.assertRaises(ValueError, pipeline.workspace, link / "subdir")
        (self.root / ".batch.lock").symlink_to(target / "file")
        self.assertRaises(ValueError, pipeline.init, self.root)
        self.assertFalse((target / "file").exists())

    def test_lock(self):
        self.assertEqual(pipeline.list_jobs(self.root), [])
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertRaises(RuntimeError, pipeline.recover, self.root)
        with pipeline.exclusive(self.root) as root:
            self.assertEqual(pipeline.recover(root)["failed"], 0)
            pipeline.save(root, dict(id="demo", state="drafting"))
            self.assertEqual(pipeline.init(root), {"busy": True})
            with self.assertRaisesRegex(pipeline.Busy, "已有批次正在制作"):
                with pipeline.exclusive(self.root):
                    self.fail()
            with pipeline.exclusive(root / "second") as other:
                pipeline.recover(other)
            self.assertEqual(pipeline.get(root, "demo")["state"], "drafting")
        self.assertEqual(pipeline.init(root)["failed"], 1)
        self.assertEqual(pipeline.get(root, "demo")["state"], "failed")

    def test_signal_recovery(self):
        code = """
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import pipeline
with pipeline.exclusive(Path(sys.argv[2])) as root:
    pipeline.recover(root)
    for state in ('drafting', 'producing'):
        folder = root / 'Films' / state
        folder.mkdir(parents=True)
        (folder/'voice-000.wav').write_bytes(b'incomplete')
        pipeline.save(root, dict(id=state, state=state, folder=str(folder)))
    print('ready', flush=True)
    time.sleep(10)
"""
        for sig in (signal.SIGTERM, signal.SIGKILL):
            home = self.root / str(sig)
            with subprocess.Popen([sys.executable, "-IB", "-c", code, SOURCE, home],
                                  text=True, stdout=subprocess.PIPE) as child:
                try:
                    self.assertEqual(child.stdout.readline().strip(), "ready")
                    start = time.monotonic()
                    self.assertEqual(pipeline.init(home), {"busy": True})
                    self.assertLess(time.monotonic() - start, .25)
                    self.assertEqual(pipeline.get(home, "drafting")["state"], "drafting")
                    self.assertTrue((home / "Films/producing/voice-000.wav").exists())
                finally:
                    child.send_signal(sig)
                    child.wait(timeout=2)
            self.assertEqual(child.returncode, -sig)
            self.assertEqual(pipeline.init(home), dict(failed=2, cleaned=2, retained=0))
            self.assertEqual({row["state"] for row in pipeline.list_jobs(home)}, {"failed"})
            self.assertFalse(any((home / "Films").iterdir()))
            self.assertEqual(pipeline.init(home)["failed"], 0)

    def test_keep_master_and_unowned(self):
        pipeline.init(self.root)
        films = self.root / "Films"
        for key in ("producing", "approved", "untouched"):
            folder = films / key
            folder.mkdir(parents=True)
            (folder / "film.mp4").write_bytes(b"preserve")
        (films / ("a" * 32)).mkdir()
        pipeline.save(self.root, dict(id="approved", state="approved", folder=str(films / "approved")))
        pipeline.save(self.root, dict(id="producing", state="producing", folder=str(films / "producing")))
        pipeline.save(self.root, dict(id="different", state="drafting", folder=str(films / "untouched")))
        self.assertEqual(pipeline.init(self.root), dict(failed=2, cleaned=1, retained=1))
        self.assertEqual(pipeline.get(self.root, "approved")["state"], "approved")
        self.assertEqual(len(list(films.glob("*/film.mp4"))), 3)

    def test_topics_are_not_truncated(self):
        pipeline.init(self.root)
        for i in range(282):
            pipeline.save(self.root, dict(id=str(i), title="title", topicKey="topic-" + str(i), state="approved"))
        pipeline.save(self.root, dict(id="0", title="updated"))
        self.assertEqual({v["topicKey"] for v in pipeline.list_jobs(self.root)},
                         {"topic-" + str(i) for i in range(282)})

    def old(self):
        self.db.parent.mkdir(parents=True)
        with contextlib.closing(sqlite3.connect(self.db)) as db, db:
            db.executescript("CREATE TABLE orders(id); CREATE TABLE relays(id)")
        folder = self.db.parent / "reviews/001"
        folder.mkdir(parents=True)
        (folder / "review-take.mp4").write_bytes(b"synthetic movie")
        (folder / ("a" * 64 + ".mp4")).write_bytes(b"silent partial")
        (folder / "empty.mp4").touch()
        teams = self.root / "AgentTeams"
        teams.mkdir()
        self.teams = teams
        voice = dict(provider="eleven", voice="a" * 64, name="配音甲 · 冷静解说", rate=100)
        spec = dict(worldTheme="dark_cinema", aspect="9:16", minSeconds=95, narration=voice,
                    presenter=dict(scope=voice["voice"], name="主持甲"))
        self.team = dict(id="tech", title="未来频道", defaultPlan="second", defaultCopyId="b",
                         productionPlans=[dict(id="first", project="tech", picture=dict(spec={})),
                                          dict(id="second", project="tech", picture=dict(spec=spec))],
                         copyBlueprints=[dict(id="a", referenceSeconds=50, project="tech"),
                                         dict(id="b", referenceSeconds=123, project="tech", name="商业博弈",
                                              blocks=[dict(pattern="开场"), dict(pattern="隐藏", enabled=False)])])
        (teams / "tech.json").write_text(json.dumps(self.team))
        (teams / "beta.json").write_text(json.dumps(dict(id="beta", title="乙频道", defaultNarration=dict(
            provider="mac", voice="meijia", rate=120))))
        people = self.root / "Orca/tech/Creative"
        directory = people / "Presenters"
        directory.mkdir(parents=True)
        host = dict(id="12345678-1234-1234-1234-123456789012", name="主持甲", delivery="冷静解说",
                    photoHash=hashlib.sha256(b"test photo").hexdigest(),
                    voice=dict(id="fake-voice-123", name="配音甲", locked=False))
        self.photo = directory / (host["id"] + ".jpg")
        self.photo.write_bytes(b"test photo")
        self.profile = people / "profiles.json"
        self.profile.write_text(json.dumps(dict(showroom=dict(people=[host]))))

    def test_primary_and_reviews(self):
        self.old()
        result = pipeline.migrate(self.root)
        self.assertEqual(result["projects"], ["beta", "tech"])
        self.assertEqual(result["history"], 1)
        self.assertTrue(result["recipeInstalled"])
        self.assertEqual(result["warnings"], {})
        row, = pipeline.list_jobs(self.root)
        self.assertEqual(row["state"], "history")
        self.assertEqual(Path(row["path"]), self.archive / "control/reviews/001/review-take.mp4")
        self.assertEqual(Path(row["path"]).read_bytes(), b"synthetic movie")
        recipe = json.loads(self.recipe.read_bytes())
        self.assertEqual(recipe["channel"], "未来频道")
        self.assertEqual(recipe["active"], "business")
        self.assertEqual(recipe["copies"]["business"], {"referenceSeconds":123, "outline":"开场"})
        self.assertEqual(recipe["settings"]["world"], "dark_cinema")
        self.assertEqual(recipe["settings"]["aspect"], "9:16")
        self.assertEqual(recipe["settings"]["elevenVoice"], "fake-voice-123")
        self.assertEqual(recipe["settings"]["presenter"], str(self.photo))
        catalog = json.loads((self.archive / pipeline.CATALOG).read_bytes())
        self.assertEqual(catalog["beta"]["settings"]["voice"], "Meijia")
        self.assertEqual(catalog["beta"]["settings"]["rate"], 252)
        self.assertEqual(pipeline.migrate(self.root)["addedReviews"], 0)

    def test_no_overwrite_and_select(self):
        self.old()
        self.assertRaises(ValueError, pipeline.migrate, self.root, "unknown")
        self.assertFalse(self.archive.exists())
        self.assertTrue(pipeline.migrate(self.root, "beta")["recipeInstalled"])
        self.assertEqual(json.loads(self.recipe.read_bytes())["channel"], "乙频道")
        self.recipe.write_bytes(b"keep custom, even if invalid")
        self.assertFalse(pipeline.migrate(self.root, "tech")["recipeInstalled"])
        self.assertEqual(self.recipe.read_bytes(), b"keep custom, even if invalid")

    def test_preexisting_recipe(self):
        self.old()
        self.recipe.write_bytes(b"never replace")
        self.assertFalse(pipeline.migrate(self.root)["recipeInstalled"])
        self.assertEqual(self.recipe.read_bytes(), b"never replace")

    def test_ambiguous_voice(self):
        self.old()
        profile = json.loads(self.profile.read_bytes())
        profile["showroom"]["people"] *= 2
        self.profile.write_text(json.dumps(profile))
        result = pipeline.migrate(self.root)
        self.assertEqual(len(result["warnings"]["tech"]), 2)
        settings = json.loads(self.recipe.read_bytes())["settings"]
        self.assertEqual((settings["tts"], settings["elevenVoice"], settings["presenter"]), ("eleven", "", ""))

    def test_backfill_136(self):
        self.old()
        # Emulate a clone already migrated by 136 with new 2.x work.
        self.archive.mkdir()
        os.replace(self.db.parent, self.archive / "control")
        os.replace(self.teams, self.archive / "teams")
        (self.archive / "summary.json").write_text('{"history":0}')
        pipeline.init(self.root)
        pipeline.save(self.root, dict(id="live", title="new film", state="approved"))
        self.assertEqual(pipeline.migrate(self.root)["addedReviews"], 1)
        self.assertEqual(pipeline.migrate(self.root)["addedReviews"], 0)
        self.assertEqual(len(pipeline.list_jobs(self.root)), 2)
        self.assertEqual(pipeline.get(self.root, "live")["state"], "approved")
        self.assertEqual(json.loads(self.recipe.read_bytes())["channel"], "未来频道")

    def test_bad_publication_rolls_back(self):
        self.old()
        original = self.db.read_bytes()
        real_link = os.link
        def interrupted(source, target):
            if target == self.recipe:
                raise OSError("injected publication fault")
            return real_link(source, target)
        with patch.object(os, "link", interrupted):
            self.assertRaisesRegex(OSError, "injected", pipeline.migrate, self.root)
        self.assertEqual(original, self.db.read_bytes())
        self.assertFalse(self.recipe.exists())
        self.assertTrue((self.db.parent / "reviews/001/review-take.mp4").exists())
        self.assertTrue(pipeline.migrate(self.root)["recipeInstalled"])

    def test_kill_after_recipe_before_commit(self):
        self.old()
        code = """
import os, sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import pipeline
unlink = Path.unlink
def interrupt(path, *args, **kwargs):
    if path.name == pipeline.PENDING:
        os._exit(71)
    return unlink(path,*args,**kwargs)
Path.unlink = interrupt
pipeline.migrate(Path(sys.argv[2]))
"""
        proc = subprocess.run([sys.executable, "-IB", "-c", code, SOURCE, self.root])
        self.assertEqual(proc.returncode, 71)
        self.assertEqual(json.loads(self.recipe.read_bytes())["channel"], "未来频道")
        self.assertRaises(RuntimeError, pipeline.list_jobs, self.root)
        self.assertTrue(pipeline.migrate(self.root, "beta")["recipeInstalled"])
        self.assertEqual(json.loads(self.recipe.read_bytes())["channel"], "乙频道")

    def test_refuse_orphan_link(self):
        pipeline.init(self.root)
        folder = self.root / "Films/demo"
        folder.mkdir(parents=True)
        pipeline.save(self.root, dict(id="demo", state="producing", folder=str(folder)))
        folder.rmdir()
        target = self.root / "target"
        target.mkdir()
        folder.symlink_to(target)
        self.assertEqual(pipeline.init(self.root)["retained"], 1)
        self.assertTrue(target.exists())
        self.assertEqual(pipeline.get(self.root,"demo")["state"], "failed")


if __name__ == "__main__":
    unittest.main()
