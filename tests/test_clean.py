"""Runs the real script against an invented ~/.claude. python3 tests/test_clean.py"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "skills/clean-your-shit/scripts/clean.py"
OLD = time.time() - 60 * 86400


def stamp(days_ago):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - days_ago * 86400))


class Clean(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name).resolve() / "claude"
        for name in ("deck", "slides", "notes", "typed", "opened"):
            self.skill(self.home / "skills" / name, name)
        self.skill(self.home / "skills" / "fresh", "fresh", OLD=False)
        for pid, extra in (("idle", None), ("hooked", "hooks"), ("busy", None)):
            root = self.home / "plugins/cache/shop" / pid / "1.0"
            self.skill(root / "skills" / "one", f"{pid} one")
            if extra:
                (root / extra).mkdir()
        self.write("plugins/installed_plugins.json", {"plugins": {
            f"{p}@shop": [{"installPath": str(self.home / "plugins/cache/shop" / p / "1.0"), "installedAt": stamp(60)}]
            for p in ("idle", "hooked", "busy")}})
        self.settings = {"model": "opus", "enabledPlugins": {"idle@shop": True, "hooked@shop": True, "busy@shop": True}}
        self.write("settings.json", self.settings)
        (self.home / "CLAUDE.md").write_text("Always answer in\n  one line.\n")
        call = self.tool("t1", "Skill", {"skill": "deck"}, 3)
        self.log("a.jsonl", [call, self.tool("t2", "Skill", {"skill": "busy:one"}, 3), self.typed("u1", "typed"),
                             self.tool("t3", "Read", {"file_path": str(self.home / "skills/opened/SKILL.md")}, 3),
                             self.tool("t4", "Skill", {"skill": "slides"}, 200),
                             {"type": "user", "uuid": "u2", "timestamp": stamp(1), "message": {"content": "why does <command-name>/notes</command-name> fail"}},
                             {"type": "user", "uuid": "u3", "timestamp": stamp(1), "message": None}])
        self.log("sub/resumed.jsonl", [call])
        self.log("old.jsonl", [{"type": "user", "timestamp": stamp(60), "message": ["Skill"]}])

    def tearDown(self):
        self.tmp.cleanup()

    def skill(self, folder, text, OLD=OLD):
        folder.mkdir(parents=True)
        f = folder / "SKILL.md"
        f.write_text(f"---\nname: x\ndescription: >\n  Makes {text}\n  <b>things</b>\n---\nNever answer in one line.\n")
        if OLD:
            os.utime(f, (OLD, OLD))

    def write(self, rel, data):
        f = self.home / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data))
        return f

    def log(self, rel, entries):
        f = self.home / "projects/p" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("".join(json.dumps(e) + "\n" for e in entries) + '{"broken "Skill"\n')
        return f

    def tool(self, uid, name, given, ago):
        return {"type": "assistant", "timestamp": stamp(ago), "message": {"content": [{"type": "tool_use", "id": uid, "name": name, "input": given}]}}

    def typed(self, uid, name):
        return {"type": "user", "uuid": uid, "timestamp": stamp(2), "message": {"content": f"<command-message>x</command-message>\n<command-name>/{name}</command-name>"}}

    def run_it(self, *args, ok=True):
        r = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, cwd=self.tmp.name,
                           env={**os.environ, "CLAUDE_CONFIG_DIR": str(self.home)})
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        return r.stdout if ok else r.stderr

    def scan(self):
        self.run_it("scan")
        data = json.loads((self.home / "clean-your-shit/scan.json").read_text())
        return data, {s["name"]: s for s in data["skills"]}

    def now_settings(self):
        return json.loads((self.home / "settings.json").read_text())

    def test_counts_uses_once_and_only_real_ones(self):
        data, s = self.scan()
        self.assertEqual({n: x["uses"] for n, x in s.items()}, {
            "deck": 1, "typed": 1, "opened": 1, "busy:one": 1, "slides": 0, "notes": 0, "fresh": 0, "idle:one": 0, "hooked:one": 0})
        self.assertEqual(s["deck"]["description"], "Makes deck <b>things</b>")
        self.assertEqual(self.now_settings(), self.settings)

    def test_plugins_are_offered_only_when_nothing_else_is_lost(self):
        data, s = self.scan()
        self.assertEqual({p["id"]: p["park"] for p in data["plugins"]}, {"idle@shop": True, "hooked@shop": False, "busy@shop": False})
        self.assertEqual((s["idle:one"]["park"], s["hooked:one"]["park"]), ("idle@shop", None))

    def test_opening_a_skill_to_review_it_is_not_a_use(self):
        self.log("a.jsonl", [self.typed("u9", "clean-your-shit"), self.tool("t9", "Read", {"file_path": str(self.home / "skills/notes/SKILL.md")}, 1)])
        _, s = self.scan()
        self.assertEqual(s["notes"]["uses"], 0)

    def test_says_who_mentions_a_skill(self):
        self.skill(self.home / "skills" / "deck-old", "x")
        with open(self.home / "skills/notes/SKILL.md", "a") as f:
            f.write("Then hand over to `deck-old`. Not deck-older.")
        _, s = self.scan()
        self.assertEqual((s["deck-old"]["mentioned_in"], s["deck"]["mentioned_in"]), (["notes"], []))

    def test_new_skills_are_not_offered(self):
        _, s = self.scan()
        self.assertIsNone(s["fresh"]["park"])

    def test_short_history_offers_nothing(self):
        (self.home / "projects/p/old.jsonl").unlink()
        data, s = self.scan()
        self.assertFalse(data["enough_history"])
        self.assertFalse(any(x["park"] for x in s.values()))

    def test_park_and_undo_leave_settings_as_they_were(self):
        self.run_it("park", "slides", "idle@shop")
        self.assertEqual(self.now_settings()["skillOverrides"], {"slides": "user-invocable-only"})
        self.assertFalse(self.now_settings()["enabledPlugins"]["idle@shop"])
        self.run_it("undo")
        self.assertEqual(self.now_settings(), self.settings)
        self.run_it("undo", ok=False)

    def test_undo_respects_later_changes(self):
        self.run_it("park", "slides", "notes")
        s = self.now_settings()
        s["skillOverrides"]["slides"] = "off"
        self.write("settings.json", s)
        self.run_it("undo")
        self.assertEqual(self.now_settings()["skillOverrides"], {"slides": "off"})

    def test_unknown_name_changes_nothing(self):
        self.run_it("park", "slides", "nope", ok=False)
        self.assertEqual(self.now_settings(), self.settings)

    def test_broken_settings_are_not_overwritten(self):
        f = self.home / "settings.json"
        f.write_text("{broken")
        self.run_it("park", "slides", ok=False)
        self.assertEqual(f.read_text(), "{broken")

    def test_report_rejects_what_it_cannot_find(self):
        self.scan()
        a = {"path": str(self.home / "CLAUDE.md"), "quote": "Always answer in one line."}
        b = {"path": str(self.home / "skills/deck/SKILL.md"), "quote": "Never answer in one line."}
        good = {"twins": [{"skills": ["deck", "slides"], "keep": "deck", "why": "<i>both</i>"}], "fights": [{"a": a, "b": b, "why": "w"}]}
        self.run_it("report", str(self.write("f.json", good)), "--lang", "es")
        html = (self.home / "clean-your-shit/report.html").read_text()
        self.assertIn("&lt;i&gt;both", html)
        self.assertNotIn("<i>both", html)
        bad = {"twins": [{"skills": ["deck", "ghost"], "why": "w"}], "fights": [
            {"a": {**a, "quote": "Invented."}, "b": {"path": "/etc/hosts", "quote": "localhost"}, "why": "w"}]}
        err = self.run_it("report", str(self.write("f.json", bad)), ok=False)
        for piece in ("no skill called ghost", "the quote is not in", "/etc/hosts is not one of"):
            self.assertIn(piece, err)

    def test_empty_files_are_not_history(self):
        os.utime(self.log("old.jsonl", []), (OLD, OLD))
        data, _ = self.scan()
        self.assertFalse(data["enough_history"])

    def test_output_never_writes_through_a_symlink(self):
        (self.home / "clean-your-shit").mkdir()
        for name in ("scan.json", "report.html"):
            (self.home / "clean-your-shit" / name).symlink_to(self.home / "settings.json")
        self.scan()
        self.run_it("report", str(self.write("f.json", {"twins": [], "fights": []})))
        self.assertEqual(self.now_settings(), self.settings)

    def test_names_that_would_break_the_command_are_not_offered(self):
        for name in ("deck slides", "x;rm", "-x", "idle@shop"):
            self.skill(self.home / "skills" / name, name)
        _, s = self.scan()
        self.assertEqual([s[n]["park"] for n in ("deck slides", "x;rm", "-x", "idle@shop")], [None] * 4)
        self.run_it("park", "idle@shop")
        self.assertFalse(self.now_settings()["enabledPlugins"]["idle@shop"])
        self.assertNotIn("skillOverrides", self.now_settings())

    def test_mentioning_this_skill_does_not_erase_uses(self):
        read = lambda uid, name: self.tool(uid, "Read", {"file_path": str(self.home / f"skills/{name}/SKILL.md")}, 1)
        self.log("b.jsonl", [read("r1", "slides"), {"type": "user", "timestamp": stamp(1), "message": {"content": "what does clean-your-shit do?"}},
                             read("r2", "slides"), self.tool("r3", "Bash", {"command": 'python3 "/x/clean.py" scan'}, 1), read("r4", "notes")])
        _, s = self.scan()
        self.assertEqual((s["slides"]["uses"], s["notes"]["uses"]), (2, 0))

    def test_opening_a_file_counts_only_for_that_skill(self):
        self.skill(self.home / "plugins/cache/shop/idle/1.0/skills/notes", "x")
        self.log("b.jsonl", [self.tool("r1", "Read", {"file_path": "/other/project/skills/slides/SKILL.md"}, 1),
                             self.tool("r2", "Read", {"file_path": str(self.home / "skills/notes/SKILL.md")}, 1),
                             self.tool("r3", "Read", {"file_path": str(self.home / "plugins/cache/shop/idle/0.9/skills/one/SKILL.md")}, 1)])
        _, s = self.scan()
        self.assertEqual([s[n]["uses"] for n in ("slides", "notes", "idle:notes", "idle:one")], [0, 1, 0, 1])

    def test_strange_plugin_records(self):
        root = self.home / "plugins/cache/shop/idle/1.0"
        self.skill(self.home / "outside/leak", "x")
        (root / ".claude-plugin").mkdir()
        self.write("plugins/cache/shop/idle/1.0/.claude-plugin/plugin.json", {"skills": ["../../../../../outside", 3]})
        hooked = {"installPath": str(self.home / "plugins/cache/shop/hooked/1.0"), "installedAt": stamp(60)}
        idle = {"installPath": str(root), "installedAt": stamp(60)}
        self.write("plugins/installed_plugins.json", {"plugins": {"idle@shop": [hooked, idle], "busy@shop": [{}], "hooked@shop": [None]}})
        data, s = self.scan()
        self.assertEqual([p["id"] for p in data["plugins"]], ["idle@shop"])
        self.assertEqual((data["plugins"][0]["park"], "idle:leak" in s), (False, False))
        self.run_it("park", "idle@shop", ok=False)
        self.assertEqual(self.now_settings(), self.settings)

    def test_two_parks_at_once_both_count(self):
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(self.home)}
        names = ("deck", "slides", "notes", "typed", "opened", "fresh")
        for r in [subprocess.Popen([sys.executable, str(SCRIPT), "park", n], env=env, stdout=subprocess.DEVNULL) for n in names]:
            self.assertEqual(r.wait(), 0)
        self.assertEqual(set(self.now_settings()["skillOverrides"]), set(names))
        for _ in names:
            self.run_it("undo")
        self.assertEqual(self.now_settings(), self.settings)

    def test_failed_write_leaves_nothing_to_undo(self):
        (self.home / "settings.json").write_text('{"x": 1e400}')
        self.run_it("park", "slides", ok=False)
        self.assertEqual((self.home / "settings.json").read_text(), '{"x": 1e400}')
        self.assertIn("Nothing to undo", self.run_it("undo", ok=False))

    def test_undo_only_touches_what_park_writes(self):
        self.write("clean-your-shit/parked.json", [[{"key": "model", "name": "x", "had": False, "had_group": True, "after": "opus"}]])
        self.run_it("undo", ok=False)
        self.assertEqual(self.now_settings(), self.settings)

    def test_undo_keeps_an_empty_group(self):
        self.write("settings.json", {**self.settings, "skillOverrides": {}})
        self.run_it("park", "slides", "notes")
        self.run_it("undo")
        self.assertEqual(self.now_settings()["skillOverrides"], {})

    def test_report_rejects_false_pairs(self):
        self.skill(self.home / "plugins/cache/shop/idle/1.0/skills/two", "x")
        self.scan()
        q = {"path": str(self.home / "CLAUDE.md"), "quote": "Always answer"}
        err = self.run_it("report", str(self.write("f.json", {"twins": [
            {"skills": ["deck", "slides", "slides"], "why": "w"}, {"skills": ["idle:one", "idle:two"], "why": "w"}],
            "fights": [{"a": q, "b": q, "why": "w"}]})), ok=False)
        for piece in ("twin 1: needs two", "twin 2: both belong", "fight 1: both sides"):
            self.assertIn(piece, err)


if __name__ == "__main__":
    unittest.main()
