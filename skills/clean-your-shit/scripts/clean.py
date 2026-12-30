#!/usr/bin/env python3
"""Find unused, duplicated and contradictory Claude Code skills. Python 3.9+, no dependencies.

clean.py scan [--days 90]                 read-only inventory; full version in scan.json
clean.py report findings.json [--lang es] check the findings and write report.html
clean.py park NAME...                     hide skills, or switch off name@marketplace plugins
clean.py undo                             put the last parked batch back
"""
import argparse
import base64
import collections
import json
import os
import random
import re
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from html import escape
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

HOME = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
OUT = HOME / "clean-your-shit"
HIDDEN = "user-invocable-only"  # gone from Claude's list, still there as /name
PARKED = {"skillOverrides": HIDDEN, "enabledPlugins": False}  # the only two settings this script writes
SAFE_NAME = re.compile(r"\w[\w.-]*")  # the page writes a command: a space would split one name into two
DAY = 86400
NEW_DAYS = 14
MIN_HISTORY_DAYS = 14


def read_json(path, default):
    if not path.exists():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as err:
        sys.exit(f"Nothing changed. {path} is not valid JSON: {err}")
    if default is not None and not isinstance(data, type(default)):
        sys.exit(f"Nothing changed. {path} does not have the expected format.")
    return data


def write_text(path, text):
    """Atomic, so a crash never leaves half a file. Replaces a symlink instead of writing through it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    if path.exists():
        os.chmod(tmp, path.stat().st_mode & 0o777)
    os.replace(tmp, path)


def write_json(path, data):
    write_text(path, json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def write_settings(data):
    write_json(Path(os.path.realpath(HOME / "settings.json")), data)  # often a symlink into a dotfiles repo


@contextmanager
def locked():
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / ".lock", "a") as f:
        if fcntl:  # shortcut: no lock on Windows; use msvcrt if two parks at once ever happen there
            fcntl.flock(f, fcntl.LOCK_EX)
        yield


# ---------- inventory

def describe(skill_md):
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    front = re.match(r"---\r?\n(.*?)\r?\n---", text, re.S)
    front = front[1] if front else ""
    # shortcut: reads the two fields it needs, not full YAML; swap in a parser if descriptions come out wrong
    m = re.search(r"^description:[ \t]*(.*(?:\n[ \t]+.*)*)", front, re.M)
    words = re.sub(r"\s+", " ", m[1]).strip() if m else ""
    words = re.sub(r"^[>|][-+]? ", "", words).strip("\"'")
    hidden = bool(re.search(r"^disable-model-invocation:[ \t]*true", front, re.M))
    return words, hidden


def skill_files(root, manifest=None):
    folders = [root / "skills"]
    extra = (manifest or {}).get("skills")
    extra = [extra] if isinstance(extra, str) else extra if isinstance(extra, list) else []
    folders += [root / p for p in extra if isinstance(p, str) and root.resolve() in [(root / p).resolve(), *(root / p).resolve().parents]]
    found = {}
    for folder in folders:
        for f in [folder / "SKILL.md", *sorted(folder.glob("*/SKILL.md"))]:
            if f.is_file():
                found[f.resolve()] = f
    return list(found.values())


def born(path):
    st = path.stat()
    return getattr(st, "st_birthtime", st.st_mtime)


def inventory(now):
    settings = read_json(HOME / "settings.json", {})
    overrides = settings.get("skillOverrides") or {}
    skills, plugins = [], []

    def add(f, name, plugin, since):
        words, hidden = describe(f)
        state = "on" if plugin else overrides.get(name, "on")
        skills.append({"name": name, "plugin": plugin, "path": str(f), "description": words,
                       "new": now - since < NEW_DAYS * DAY, "hidden": hidden or state in (HIDDEN, "off")})

    for f in skill_files(HOME):
        add(f, f.parent.name, None, min(born(f), born(f.parent)))  # an update rewrites the file, not the folder
    installed = read_json(HOME / "plugins" / "installed_plugins.json", {}).get("plugins") or {}
    for pid, records in installed.items():
        if not (settings.get("enabledPlugins") or {}).get(pid):
            continue
        records = [r for r in (records if isinstance(records, list) else [records])
                   if isinstance(r, dict) and r.get("installPath") and Path(r["installPath"]).is_dir()]
        if not records:
            continue
        record = next((r for r in records if r.get("scope") == "user"), records[-1])
        root = Path(record["installPath"])
        manifest = read_json(root / ".claude-plugin" / "plugin.json", {})
        try:
            since = time.mktime(time.strptime(str(record.get("installedAt"))[:19], "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            since = born(root)
        files = skill_files(root, manifest)
        for f in files:
            add(f, pid.split("@")[0] + ":" + f.parent.name, pid, since)
        parts = {"hooks": ["hooks"], "commands": ["commands"], "agents": ["agents"], "mcpServers": [".mcp.json"],
                 "lspServers": [".lsp.json"], "outputStyles": ["output-styles"]}
        roots = [Path(r["installPath"]) for r in records]  # switching it off affects every copy
        manifests = [read_json(x / ".claude-plugin" / "plugin.json", {}) for x in roots]
        also = [k for k, names in parts.items() if any(m.get(k) for m in manifests) or any((x / n).exists() for x in roots for n in names)]
        if files:
            plugins.append({"id": pid, "also": also, "safe": all(SAFE_NAME.fullmatch(x) for x in pid.split("@"))})
    return skills, plugins


# ---------- usage

def uses_in(args):
    """Every recorded use in one transcript: (unique id, day, name, or path of the SKILL.md that was read)."""
    path, cutoff = args
    found, reviewing = [], False
    try:
        with open(path, "rb") as f:
            for raw in f:
                if not any(k in raw for k in (b'"Skill"', b"<command-name>", b"SKILL.md", b"clean.py")):
                    continue
                try:
                    entry = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(entry, dict) or str(entry.get("timestamp") or "") < cutoff:
                    continue
                day = str(entry["timestamp"])[:10]
                message = entry.get("message")
                content = message.get("content") if isinstance(message, dict) else None
                if entry.get("type") == "user":
                    texts = [content] if isinstance(content, str) else [
                        str(b.get("text")) for b in (content if isinstance(content, list) else []) if isinstance(b, dict) and b.get("type") == "text"]
                    for t in texts:
                        # only a message that starts with the tag is a typed command; the rest quotes one
                        m = re.match(r"\s*(?:<command-message>.*?</command-message>\s*)?<command-name>/?([^<]+)</command-name>", t, re.S)
                        if m:
                            found.append((str(entry.get("uuid")), day, m[1].strip()))
                            reviewing = reviewing or m[1].strip().endswith("clean-your-shit")
                elif entry.get("type") == "assistant" and isinstance(content, list):
                    for b in content:
                        if not isinstance(b, dict) or b.get("type") != "tool_use":
                            continue
                        given = b.get("input") if isinstance(b.get("input"), dict) else {}
                        if b.get("name") == "Skill" and given.get("skill"):
                            found.append((str(b.get("id")), day, str(given["skill"]).lstrip("/")))
                            reviewing = reviewing or str(given["skill"]).endswith("clean-your-shit")
                        elif b.get("name") == "Bash" and "clean.py scan" in str(given.get("command")).replace('"', "").replace("'", ""):
                            reviewing = True
                        elif b.get("name") == "Read" and not reviewing:  # a review opens skills without using them
                            p = str(given.get("file_path")).replace("\\", "/")
                            if p.endswith("/SKILL.md"):
                                found.append((str(b.get("id")), day, p))
    except OSError:
        pass
    return found


def first_day(path):
    """When a transcript starts. File dates lie: copies look new and empty files look old."""
    try:
        with open(path, "rb") as f:
            for raw, _ in zip(f, range(50)):
                m = re.search(rb'"timestamp":\s*"(\d{4}-\d\d-\d\d)T', raw)
                if m:
                    return m[1].decode()
    except OSError:
        pass
    return None


def usage(days, now, paths):
    files = [(str(p), p.stat().st_mtime) for p in (HOME / "projects").rglob("*.jsonl")]
    cutoff = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now - days * DAY))
    jobs = [(p, cutoff) for p, m in files if m >= now - days * DAY]
    seen, count, last = set(), collections.Counter(), {}
    workers = max(1, min(4, (os.cpu_count() or 2) // 2))
    with ProcessPoolExecutor(workers) as pool:
        starts = [d for d in pool.map(first_day, [p for p, _ in files], chunksize=256) if d]
        for found in pool.map(uses_in, jobs, chunksize=64):
            for uid, day, name in found:
                if name.endswith("/SKILL.md"):
                    old = re.search(r"/plugins/cache/[^/]+/([^/]+)/.*?([^/]+)/SKILL\.md$", name)  # maybe an older version
                    name = paths.get(name) or (f"={old[1]}:{old[2]}" if old else None)
                if name and (uid, name) not in seen:  # resumed sessions copy old entries
                    seen.add((uid, name))
                    count[name] += 1
                    last[name] = max(last.get(name, ""), day)
    if not starts:
        return count, last, 0
    start = time.mktime(time.strptime(min(starts), "%Y-%m-%d"))
    return count, last, max(0, min(days, int((now - start) / DAY)))


def scan(days):
    now = time.time()
    skills, plugins = inventory(now)
    # "=name" is a use of exactly that skill, known by the file that was opened
    paths = {str(p).replace("\\", "/"): "=" + s["name"] for s in skills for p in (s["path"], Path(s["path"]).resolve())}
    count, last, covered = usage(days, now, paths)
    personal = {s["name"] for s in skills if not s["plugin"]}
    for s in skills:
        keys = {s["name"], "=" + s["name"]}
        bare = s["name"].split(":")[-1]
        if bare not in personal:  # it may mean the plugin's skill: credit it rather than call it unused
            keys.add(bare)
        s["uses"] = sum(count.get(k, 0) for k in keys)
        s["last_used"] = max([last.get(k, "") for k in keys])
        s["mentioned_in"] = []
    bodies = {s["name"]: Path(s["path"]).read_text(encoding="utf-8", errors="replace") for s in skills}
    for s in skills:
        if not s["plugin"] and "-" in s["name"]:  # one-word names match ordinary prose
            word = re.compile(r"(?<![\w-])" + re.escape(s["name"]) + r"(?![\w-])")
            s["mentioned_in"] = [n for n, body in bodies.items() if n != s["name"] and word.search(body)]
    enough = covered >= MIN_HISTORY_DAYS
    for s in skills:
        s["can_park"] = not s["plugin"] and not s["hidden"] and bool(SAFE_NAME.fullmatch(s["name"]))
        s["park"] = s["name"] if enough and s["can_park"] and not s["uses"] and not s["new"] else None
    for p in plugins:
        mine = [s for s in skills if s["plugin"] == p["id"]]
        p["skills"], p["unused"] = len(mine), sum(not s["uses"] for s in mine)
        p["park"] = enough and p["unused"] == p["skills"] and not p["also"] and p["safe"] and not any(s["new"] for s in mine)
        if p["park"]:
            for s in mine:
                s["park"] = p["id"]
    here = Path.cwd()
    files = [HOME / "CLAUDE.md", *sorted((HOME / "rules").rglob("*.md")), here / "CLAUDE.md", here / "CLAUDE.local.md",
             here / ".claude" / "CLAUDE.md", *sorted((here / ".claude" / "rules").rglob("*.md"))]
    top = sorted((s for s in skills if s["uses"]), key=lambda s: -s["uses"])[:8]
    instructions = [str(f) for f in files if f.is_file()] + [s["path"] for s in top]
    return {"days": covered, "enough_history": enough, "folder": str(OUT), "skills": sorted(skills, key=lambda s: (-s["uses"], s["name"])),
            "plugins": plugins, "instructions": list(dict.fromkeys(instructions))}


def brief(data):
    """What Claude needs to judge, without the paths and flags."""
    used = sum(bool(s["uses"]) for s in data["skills"])
    lines = [f"{len(data['skills'])} skills, {used} used, {len(data['skills']) - used} with no recorded use, in {data['days']} days",
             "" if data["enough_history"] else "Too little history: do not call anything unused.", "uses  skill: description"]
    for s in data["skills"]:
        flags = [w for w, on in (("new", s["new"]), ("hidden", s["hidden"]), ("can be parked", s["park"])) if on]
        flags += ["mentioned in " + ", ".join(s["mentioned_in"])] if s["mentioned_in"] else []
        lines.append(f"{s['uses']:4}  {s['name']}: {s['description'][:260]}" + (f"  [{'; '.join(flags)}]" if flags else ""))
    lines += ["", "instructions to read:", *data["instructions"], "", f"folder: {data['folder']}  (paths of every skill in scan.json)"]
    return "\n".join(lines)


# ---------- report

LABELS = {
    "en": {
        "title": "You have {n} skills. You used {u}.", "days": "Counted over the last {d} days of Claude Code history on this computer.",
        "short": "Only {d} days of history: too little to call anything unused, so nothing is picked for you.",
        "shelf": "On the shelf", "pile": "In the pile", "pile_note": "No recorded use. Click a white label to pick it. Yellow ones belong to a plugin that can only go as a whole, are new, or are already hidden.",
        "empty": "Nothing here. Suspiciously tidy.", "twins": "Twins", "twins_note": "Two skills that would answer the same request.", "keep": "Keep",
        "tie": "Your call", "uses": "used {n} times", "mentioned": "Named in","fights": "Fights", "fights_note": "Two instructions Claude cannot obey at once.", "none": "None found.",
        "plugins": "Plugins you barely touch", "plugin_row": "{x} of {n} skills without use", "whole": "Plugins go whole or not at all, in /plugin.",
        "picked": "picked", "copy": "Copy command", "copied": "Copied. Paste it in Claude Code.", "manual": "Select the command and copy it.", "nothing": "Pick something first",
        "undo": "Nothing gets deleted. You can still call a parked skill by name, and /clean-your-shit undo brings everything back.",
    },
    "es": {
        "title": "Tienes {n} skills. Has usado {u}.", "days": "Contado sobre los últimos {d} días de historial de Claude Code en este ordenador.",
        "short": "Solo hay {d} días de historial: es poco para dar algo por no usado, así que no hay nada marcado.",
        "shelf": "En la estantería", "pile": "En el montón", "pile_note": "Sin uso registrado. Pincha una etiqueta blanca para marcarla. Las amarillas son de un plugin que solo se quita entero, son nuevas o ya están ocultas.",
        "empty": "Aquí no hay nada. Sospechosamente ordenado.", "twins": "Gemelas", "twins_note": "Dos skills que responderían a lo mismo.", "keep": "Quédate con",
        "tie": "Tú decides", "uses": "{n} usos", "mentioned": "La nombran en","fights": "Peleas", "fights_note": "Dos instrucciones que Claude no puede cumplir a la vez.", "none": "No he encontrado ninguna.",
        "plugins": "Plugins que casi no tocas", "plugin_row": "{x} de {n} skills sin uso", "whole": "Un plugin se quita entero o no se quita, desde /plugin.",
        "picked": "marcadas", "copy": "Copiar comando", "copied": "Copiado. Pégalo en Claude Code.", "manual": "Selecciona el comando y cópialo.", "nothing": "Marca algo primero",
        "undo": "No se borra nada. Puedes seguir llamando por su nombre a una skill apartada, y /clean-your-shit undo lo deja todo como estaba.",
    },
}

CSS = """
:root{--ink:#10291f;--foam:#e6f2f5;--scour:#0c6b46;--sponge:#ffd21f;--glove:#ff9db0;--label:#fff}
*{box-sizing:border-box}body{margin:0;background:var(--foam);color:var(--ink);font:16px/1.5 ui-rounded,"SF Pro Rounded",Nunito,"Segoe UI",system-ui,sans-serif;padding-bottom:110px}
.in{max-width:1080px;margin:0 auto;padding:0 28px}h1,h2{font-family:"Arial Rounded MT Bold",ui-rounded,Nunito,"Segoe UI Black",system-ui,sans-serif;font-weight:800;margin:0;text-wrap:balance}
h1{font-size:clamp(36px,6.4vw,68px);line-height:1.02;letter-spacing:-.02em;padding-top:52px}h2{font-size:26px;line-height:1.2}p{margin:8px 0 0;max-width:68ch}
.shelf{padding:34px 0 0}.row{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px;padding-bottom:12px;border-bottom:14px solid var(--scour);position:relative;padding-right:150px}.row img{position:absolute;right:14px;bottom:-5px;width:124px}
.tag{font:inherit;font-size:14px;line-height:1.3;background:var(--label);color:var(--ink);border:0;border-radius:3px;padding:6px 10px;max-width:100%;overflow-wrap:anywhere;text-align:left}
.row b{font-weight:700;color:var(--scour);margin-left:6px}
.pile{background:var(--sponge);padding:30px 0 46px}.heap{display:flex;flex-wrap:wrap-reverse;justify-content:center;margin:34px 0 0;padding:0 8px;list-style:none}
.heap li{margin:2px -1px;transform:rotate(var(--r)) translateY(var(--y))}.heap li:has(button){z-index:1}.heap li:hover,.heap li:focus-within{z-index:2}
.heap .tag{box-shadow:0 2px 0 rgba(16,41,31,.35)}.heap span.tag{background:#ffe474}
button.tag{cursor:pointer}button.tag[aria-pressed=true]{background:var(--glove)}button.tag[aria-pressed=true]::before{content:"\\2713\\00a0"}
html{scroll-padding-bottom:150px}:focus-visible{outline:3px solid var(--scour);outline-offset:3px}section.in{padding-top:44px}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:4px 28px;margin-top:22px;max-width:900px}.pair>*{min-width:0}.pair .why{grid-column:1/-1;margin:0}
.pair .name{font-weight:700;font-size:19px;overflow-wrap:anywhere}.uses{white-space:nowrap}.keep{color:var(--scour);font-weight:700}
.pair blockquote{margin:0;padding:14px 16px;background:var(--label);overflow-wrap:anywhere}.pair blockquote+blockquote{background:var(--glove)}.pair cite{display:block;font-style:normal;font-size:14px;margin-top:8px}
.plug{margin:14px 0 0;padding:0;list-style:none}.plug li{padding:4px 0}
.bar{position:fixed;inset:auto 0 0;background:var(--ink);color:#fff;padding:14px 0}.bar .in{display:flex;gap:18px;align-items:center}.bar code{flex:1;min-width:0;white-space:nowrap;overflow:auto;font:14px ui-monospace,Menlo,monospace;user-select:all}
.bar button{font:inherit;font-weight:700;background:var(--sponge);color:var(--ink);border:0;border-radius:3px;padding:10px 16px;cursor:pointer;white-space:nowrap}.bar button:focus-visible{outline-color:#fff}
@media(max-width:640px){.heap li{margin:3px;transform:none}.row{padding-right:0;padding-bottom:104px}.row img{width:96px}.pair{grid-template-columns:1fr}.bar .in{flex-wrap:wrap;gap:8px 14px}.bar code{order:3;flex-basis:100%}}
"""

JS = """
const L=JSON.parse(document.getElementById('labels').textContent),tags=[...document.querySelectorAll('button[data-park]')],cmd=document.getElementById('cmd'),n=document.getElementById('n'),go=document.getElementById('go');
function names(){return [...new Set(tags.filter(t=>t.getAttribute('aria-pressed')==='true').map(t=>t.dataset.park))]}
function draw(){const x=names();n.textContent=x.length+' '+L.picked;cmd.textContent=x.length?'/clean-your-shit park '+x.join(' '):'';go.textContent=L.copy}
tags.forEach(t=>t.addEventListener('click',()=>{const on=t.getAttribute('aria-pressed')!=='true';tags.filter(o=>o.dataset.park===t.dataset.park).forEach(o=>o.setAttribute('aria-pressed',on));draw()}));
go.addEventListener('click',async()=>{if(!cmd.textContent){go.textContent=L.nothing;return}
try{await navigator.clipboard.writeText(cmd.textContent);go.textContent=L.copied}catch(e){getSelection().selectAllChildren(cmd);go.textContent=L.manual}});draw();
"""


def flat(text):
    return re.sub(r"\s+", " ", text).strip()


def check(findings, data):
    errors, names = [], {s["name"]: s["plugin"] for s in data["skills"]}
    if not isinstance(findings, dict) or any(not isinstance(findings.get(k), list) for k in ("twins", "fights")):
        return ["findings.json needs two lists: twins and fights"]
    for n, t in enumerate(findings["twins"], 1):
        pair = t.get("skills") or []
        if len(pair) != 2 or pair[0] == pair[1]:
            errors.append(f"twin {n}: needs two different skills")
        elif names.get(pair[0]) and names.get(pair[0]) == names.get(pair[1]):
            errors.append(f"twin {n}: both belong to the same plugin")
        errors += [f"twin {n}: no skill called {s}" for s in pair if s not in names]
        if t.get("keep") and t["keep"] not in pair:
            errors.append(f"twin {n}: keep must be one of the two")
        if not t.get("why"):
            errors.append(f"twin {n}: why is empty")
    allowed = {os.path.realpath(p) for p in [*data["instructions"], *(s["path"] for s in data["skills"])]}
    for n, f in enumerate(findings["fights"], 1):
        if not f.get("why"):
            errors.append(f"fight {n}: why is empty")
        if f.get("a") == f.get("b"):
            errors.append(f"fight {n}: both sides are the same quote")
        for side in ("a", "b"):
            one = f.get(side) or {}
            path, quote = str(one.get("path") or ""), flat(str(one.get("quote") or ""))
            if os.path.realpath(path) not in allowed:
                errors.append(f"fight {n}{side}: {path or 'no path'} is not one of the scanned files")
            elif not quote or quote not in flat(Path(path).read_text(encoding="utf-8", errors="replace")):
                errors.append(f"fight {n}{side}: the quote is not in {path}")
    return errors


def page(data, findings, lang):
    L, e = LABELS[lang], lambda s: escape(str(s))
    skills = data["skills"]
    by_name = {s["name"]: s for s in skills}
    used, idle = [s for s in skills if s["uses"]], [s for s in skills if not s["uses"]]
    offered = {s["park"] for s in idle if s["park"]}
    rnd = random.Random(7)  # same pile every time
    rnd.shuffle(idle)

    def button(name, label):
        return f'<button class="tag" data-park="{e(name)}" aria-pressed="false">{e(label)}</button>'

    heap = ""
    for s in idle:
        tag = button(s["park"], s["name"]) if s["park"] else f'<span class="tag" title="{e(s["plugin"] or "")}">{e(s["name"].split(":")[-1])}</span>'
        tilt = min(13, 4 + 60 / len(s["name"]))  # long labels tilt less, or they cover their neighbours
        heap += f'<li style="--r:{rnd.uniform(-tilt, tilt):.1f}deg;--y:{rnd.uniform(-7, 7):.0f}px">{tag}</li>'
    shelf = "".join(f'<span class="tag">{e(s["name"])}<b>{s["uses"]}</b></span>' for s in used)

    twins = ""
    for t in findings["twins"]:
        cells = ""
        for name in t["skills"]:
            s = by_name[name]
            loser = t.get("keep") and name != t["keep"] and s["can_park"] and name not in offered
            mark = f'<span class="keep">{L["keep"]}</span> ' if name == t.get("keep") else ""
            needs = f'<br>{L["mentioned"]} {e(", ".join(s["mentioned_in"]))}' if s["mentioned_in"] and name != t.get("keep") else ""
            title = button(name, name) if loser else f'<span class="name">{e(name)}</span>'
            cells += f'<div>{mark}{title} <span class="uses">{L["uses"].format(n=s["uses"])}</span>{needs}</div>'
        twins += f'<div class="pair">{cells}<p class="why">{"" if t.get("keep") else L["tie"] + ". "}{e(t["why"])}</p></div>'
    fights = ""
    for f in findings["fights"]:
        sides = ""
        for side in ("a", "b"):
            p = Path(f[side]["path"])
            where = p.parent.name if p.name == "SKILL.md" else p.name
            sides += f'<blockquote>{e(f[side]["quote"])}<cite>{e(where)}</cite></blockquote>'
        fights += f'<div class="pair">{sides}<p class="why">{e(f["why"])}</p></div>'
    lazy = [p for p in data["plugins"] if p["skills"] > 1 and p["unused"] * 2 > p["skills"] and not p["park"]]
    plugins = "".join(f'<li><b>{e(p["id"].split("@")[0])}</b> {L["plugin_row"].format(x=p["unused"], n=p["skills"])}</li>' for p in lazy)
    plugins = f'<section class="in"><h2>{L["plugins"]}</h2><p>{L["whole"]}</p><ul class="plug">{plugins}</ul></section>' if lazy else ""
    logo = "data:image/svg+xml;base64," + base64.b64encode((Path(__file__).parent.parent / "logo.svg").read_bytes()).decode()
    note = L["days" if data["enough_history"] else "short"].format(d=data["days"])
    words = json.dumps({k: L[k] for k in ("picked", "copy", "copied", "manual", "nothing")}, ensure_ascii=False).replace("<", "\\u003c")
    return f"""<!DOCTYPE html><html lang="{lang}"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>clean-your-shit</title><link rel="icon" href="{logo}"><style>{CSS}</style>
<header class="in"><h1>{L['title'].format(n=len(skills), u=len(used))}</h1><p>{note}</p>
<div class="shelf"><h2>{L['shelf']}</h2><div class="row">{shelf}<img src="{logo}" alt=""></div></div></header>
<div class="pile"><div class="in"><h2>{L['pile']}</h2><p>{L['pile_note'] if idle else L['empty']}</p><ul class="heap">{heap}</ul></div></div>
<section class="in"><h2>{L['twins']}</h2><p>{L['twins_note'] if twins else L['none']}</p>{twins}</section>
<section class="in"><h2>{L['fights']}</h2><p>{L['fights_note'] if fights else L['none']}</p>{fights}</section>
{plugins}<section class="in"><p>{e(L['undo'])}</p></section>
<div class="bar"><div class="in"><span id="n" aria-live="polite"></span><code id="cmd"></code><button id="go">{L['copy']}</button></div></div>
<script type="application/json" id="labels">{words}</script><script>{JS}</script></html>"""


# ---------- changes

def park(names):
    skills, plugins = inventory(time.time())
    plugin_ids = {p["id"]: p["also"] for p in plugins}
    personal = {s["name"] for s in skills if not s["plugin"]} - set(plugin_ids)
    unknown = [n for n in names if n not in personal and n not in plugin_ids]
    if unknown:
        sys.exit("Nothing changed. Not a personal skill or an enabled name@marketplace plugin: " + ", ".join(unknown))
    more = [f"{n} ({', '.join(plugin_ids[n])})" for n in names if plugin_ids.get(n)]
    if more:
        sys.exit("Nothing changed. These plugins bring more than skills, so switch them off yourself in /plugin: " + ", ".join(more))
    settings = read_json(HOME / "settings.json", {})
    history, batch = read_json(OUT / "parked.json", []), []
    for n in dict.fromkeys(names):
        key = "enabledPlugins" if n in plugin_ids else "skillOverrides"
        value, had_group = PARKED[key], key in settings
        group = settings.setdefault(key, {})
        if group.get(n) == value or (key == "skillOverrides" and group.get(n) == "off"):
            print(f"already hidden: {n}")
            continue
        batch.append({"key": key, "name": n, "had": n in group, "had_group": had_group, "before": group.get(n), "after": value})
        group[n] = value
    if batch:
        write_json(OUT / "parked.json", history + [batch])  # first, so nothing is ever hidden without a way back
        try:
            write_settings(settings)
        except (OSError, ValueError) as err:
            write_json(OUT / "parked.json", history)
            sys.exit(f"Nothing changed. Could not write settings.json: {err}")
        print("\n".join("parked: " + c["name"] for c in batch))
        print("Takes effect in new sessions. Undo with: /clean-your-shit undo")


def undo():
    history = read_json(OUT / "parked.json", [])
    if not history:
        sys.exit("Nothing to undo.")
    settings = read_json(HOME / "settings.json", {})
    batch = history.pop()
    if any(c["key"] not in PARKED or c["after"] != PARKED[c["key"]] for c in batch):
        sys.exit("Nothing changed. parked.json has entries this script did not write.")
    for c in reversed(batch):
        group = settings.setdefault(c["key"], {})
        if group.get(c["name"]) != c["after"]:
            print(f"left alone, it was changed since: {c['name']}")
            continue
        if c["had"]:
            group[c["name"]] = c["before"]
        else:
            del group[c["name"]]
        if not group and not c["had_group"]:
            del settings[c["key"]]
        print(f"back: {c['name']}")
    write_settings(settings)
    write_json(OUT / "parked.json", history)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("scan")
    p.add_argument("--days", type=int, default=90)
    p = sub.add_parser("report")
    p.add_argument("findings", type=Path)
    p.add_argument("--lang", choices=sorted(LABELS), default="en")
    p = sub.add_parser("park")
    p.add_argument("names", nargs="+")
    sub.add_parser("undo")
    a = ap.parse_args()
    if a.cmd == "scan":
        data = scan(a.days)
        write_json(OUT / "scan.json", data)
        print(brief(data))
    elif a.cmd == "report":
        data = read_json(OUT / "scan.json", None)
        if data is None:
            sys.exit("Run scan first.")
        findings = read_json(a.findings, None)
        errors = check(findings, data)
        if errors:
            sys.exit("\n".join(errors))
        write_text(OUT / "report.html", page(data, findings, a.lang))
        print(OUT / "report.html")
    elif a.cmd == "park":
        with locked():
            park(a.names)
    else:
        with locked():
            undo()


if __name__ == "__main__":
    main()
