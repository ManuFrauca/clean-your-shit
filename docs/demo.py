"""Builds the invented setup behind docs/screenshot.png: python3 docs/demo.py <empty folder>"""
import json
import os
import sys
import time
from pathlib import Path

home = Path(sys.argv[1]).resolve()
home.mkdir(parents=True)
OLD = time.time() - 80 * 86400
USED = {"commit-message": 212, "email-tone": 148, "sql-helper": 96, "deck-maker": 41, "meeting-notes": 37, "code-review": 33,
        "invoice-reader": 18, "release-notes": 12, "weekly-report": 9, "translate-es": 6, "bug-triage": 4, "slides": 2}
IDLE = ["slides-pro", "slides-final", "slides-final-v2", "pirate-voice", "haiku-commits", "blockchain-advisor", "logo-ideas", "wedding-speech",
        "horoscope", "regex-wizard", "regex-wizard-2", "seo-guru", "growth-hacks", "meal-planner", "excel-to-json", "json-to-excel", "tweet-thread",
        "cover-letter", "apology-email", "standup-bot", "test-skill", "test-skill-copy", "asdf", "new-skill", "crypto-tax", "linkedin-guru",
        "ascii-art", "motivational-quotes"]
CLOUD = ["queues", "cron", "domains", "firewall", "storage", "edge-cache", "billing", "secrets", "logs", "dns", "email", "search"]
BODY = {"commit-message": "Explain every change in detail, with context and alternatives.", "deck-maker": "Build the deck. Never ask first.",
        "code-review": "Stop and ask before you change any file."}


def skill(folder, name):
    folder.mkdir(parents=True)
    f = folder / "SKILL.md"
    f.write_text(f"---\nname: {name}\ndescription: Demo skill {name}.\n---\n{BODY.get(name, 'Do the thing.')}\n")
    os.utime(f, (OLD, OLD))
    os.utime(folder, (OLD, OLD))


def write(rel, text):
    f = home / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)
    return f


for n in [*USED, *IDLE]:
    skill(home / "skills" / n, n)
root = home / "plugins/cache/shop/cloud/1.0"
for n in CLOUD:
    skill(root / "skills" / n, n)
(root / "hooks").mkdir()
write("plugins/installed_plugins.json", json.dumps({"plugins": {"cloud@shop": [{"installPath": str(root), "installedAt": "2026-01-01T00:00:00Z"}]}}))
write("settings.json", json.dumps({"enabledPlugins": {"cloud@shop": True}}))
write("CLAUDE.md", "Commit messages: one line, no explanations.\nIf a request is ambiguous, ask before you build.\n")
now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
write("projects/demo/a.jsonl", "".join(json.dumps({"type": "assistant", "timestamp": now, "message": {"content": [
    {"type": "tool_use", "id": f"{n}{i}", "name": "Skill", "input": {"skill": n}}]}}) + "\n"
    for n, times in {**USED, "cloud:logs": 3}.items() for i in range(times)))
write("projects/demo/old.jsonl", json.dumps({"type": "user", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(OLD))}) + "\n")
write("findings.json", json.dumps({
    "twins": [{"skills": ["deck-maker", "slides"], "keep": "deck-maker", "why": "“Make me a presentation” fits both, and each one uses a different template."},
              {"skills": ["regex-wizard", "regex-wizard-2"], "keep": None, "why": "Same description, same instructions. Nobody remembers why there are two."}],
    "fights": [{"a": {"path": str(home / "CLAUDE.md"), "quote": "Commit messages: one line, no explanations."},
                "b": {"path": str(home / "skills/commit-message/SKILL.md"), "quote": BODY["commit-message"]},
                "why": "Every commit breaks one of the two."},
               {"a": {"path": str(home / "CLAUDE.md"), "quote": "If a request is ambiguous, ask before you build."},
                "b": {"path": str(home / "skills/deck-maker/SKILL.md"), "quote": "Never ask first."},
                "why": "You ask for “a deck about Q3” and give no audience."}]}))
