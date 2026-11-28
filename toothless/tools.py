"""TOOTHLESS hands — every action the brain can take on the Mac.

Each tool is a plain function; TOOL_SPECS is the JSON schema list shared by
the Anthropic / Gemini backends and the MCP server (Claude-login mode).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

import psutil
import requests
from bs4 import BeautifulSoup

from . import config
from .memory import Memory

_MEM = Memory()
_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 12_7) AppleWebKit/605.1.15 TOOTHLESS/1.0"}


def _slug(s: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9._-]+", "-", s.strip()).strip("-")
    return s[:80] or "untitled"


def _run(cmd: list[str], timeout: int = 60) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        out = (p.stdout or "") + (("\n" + p.stderr) if p.stderr else "")
        return p.returncode, out.strip()
    except subprocess.TimeoutExpired:
        return 124, "timed out"
    except FileNotFoundError as e:
        return 127, str(e)


# ---- apps / files / urls ----------------------------------------------------
_APP_ALIASES = {
    "chrome": "Google Chrome", "google": "Google Chrome", "browser": "Google Chrome",
    "vscode": "Visual Studio Code", "vs code": "Visual Studio Code", "code": "Visual Studio Code",
    "terminal": "Terminal", "finder": "Finder", "notes": "Notes", "mail": "Mail",
    "calendar": "Calendar", "music": "Music", "spotify": "Spotify", "slack": "Slack",
    "claude": "Claude", "cursor": "Cursor", "github": "GitHub Desktop", "safari": "Safari",
    "settings": "System Preferences", "system settings": "System Preferences", "preferences": "System Preferences",
}


def open_app(name: str) -> str:
    """Open (or focus) a macOS application by name."""
    app = _APP_ALIASES.get(name.strip().lower(), name.strip())
    code, out = _run(["open", "-a", app])
    if code == 0:
        return f"Opened {app}."
    # fuzzy: look through /Applications
    cands = [p.stem for p in Path("/Applications").glob("*.app") if name.lower() in p.stem.lower()]
    if cands:
        code, out = _run(["open", "-a", cands[0]])
        if code == 0:
            return f"Opened {cands[0]}."
    return f"Could not open '{name}': {out or 'not found'}"


def open_url(url: str) -> str:
    """Open a website in the default browser."""
    u = url.strip()
    if not re.match(r"^[a-z]+://", u):
        u = "https://" + u
    code, out = _run(["open", u])
    return f"Opened {u}." if code == 0 else f"Failed to open {u}: {out}"


def open_path(path: str) -> str:
    """Open a file or folder with its default app (or reveal in Finder)."""
    p = Path(os.path.expanduser(path)).resolve()
    if not p.exists():
        return f"Path does not exist: {p}"
    code, out = _run(["open", str(p)])
    return f"Opened {p}." if code == 0 else f"Failed: {out}"


def list_apps() -> str:
    """List installed applications."""
    apps = sorted(p.stem for p in Path("/Applications").glob("*.app"))
    apps += sorted(p.stem for p in Path("/System/Applications").glob("*.app"))
    return ", ".join(apps[:120])


# ---- mac control ------------------------------------------------------------
def applescript(script: str) -> str:
    """Run AppleScript (volume, Spotify, windows, notifications, Notes, Reminders...)."""
    code, out = _run(["osascript", "-e", script], timeout=45)
    return out if out else ("done" if code == 0 else f"exit {code}")


def run_shell(command: str, timeout: int = 90) -> str:
    """Run a zsh shell command on the Mac and return its output (truncated)."""
    try:
        p = subprocess.run(command, shell=True, executable="/bin/zsh", capture_output=True, text=True,
                           timeout=timeout, cwd=str(Path.home()))
        out = (p.stdout or "") + (("\n[stderr] " + p.stderr) if p.stderr.strip() else "")
        out = out.strip() or f"(no output, exit {p.returncode})"
        return out[:6000]
    except subprocess.TimeoutExpired:
        return "timed out"


def notify(title: str, message: str) -> str:
    """Show a macOS notification banner."""
    t = title.replace('"', "'"); m = message.replace('"', "'")
    _run(["osascript", "-e", f'display notification "{m}" with title "{t}"'])
    return "notified"


def system_status() -> str:
    """CPU, memory, disk, battery, uptime of this Mac."""
    vm = psutil.virtual_memory()
    du = shutil.disk_usage("/")
    bat = psutil.sensors_battery()
    up = time.time() - psutil.boot_time()
    parts = [
        f"CPU {psutil.cpu_percent(interval=0.3):.0f}%",
        f"RAM {vm.percent:.0f}% used of {vm.total/2**30:.0f} GB",
        f"Disk {du.free/2**30:.0f} GB free of {du.total/2**30:.0f} GB",
        f"Uptime {up/3600:.1f} h",
        f"macOS {platform.mac_ver()[0]} ({platform.machine()})",
    ]
    if bat:
        parts.append(f"Battery {bat.percent:.0f}%{' charging' if bat.power_plugged else ''}")
    return " · ".join(parts)


# ---- web --------------------------------------------------------------------
def web_search(query: str, max_results: int = 6) -> str:
    """Search the web (DuckDuckGo). Returns titles, urls and snippets."""
    try:
        from ddgs import DDGS
        with DDGS() as d:
            res = list(d.text(query, max_results=max_results))
    except Exception as e:  # pragma: no cover
        return f"search failed: {e}"
    if not res:
        return "no results"
    lines = []
    for r in res:
        lines.append(f"- {r.get('title','')}\n  {r.get('href') or r.get('url','')}\n  {r.get('body','')[:220]}")
    return "\n".join(lines)


def web_read(url: str, max_chars: int = 6000) -> str:
    """Fetch a web page and return its readable text."""
    try:
        r = requests.get(url, headers=_UA, timeout=20)
        r.raise_for_status()
    except Exception as e:
        return f"fetch failed: {e}"
    soup = BeautifulSoup(r.text, "html.parser")
    for t in soup(["script", "style", "noscript", "svg", "nav", "footer", "header", "iframe"]):
        t.decompose()
    main = soup.find("article") or soup.find("main") or soup.body or soup
    text = re.sub(r"\n{3,}", "\n\n", main.get_text("\n", strip=True))
    title = soup.title.get_text(strip=True) if soup.title else url
    return f"# {title}\n{text[:max_chars]}"


# ---- writing ----------------------------------------------------------------
def write_note(title: str, content: str, open_after: bool = False) -> str:
    """Save a markdown note under data/notes and optionally open it."""
    stamp = dt.datetime.now().strftime("%Y-%m-%d")
    path = config.NOTES_DIR / f"{stamp}-{_slug(title)}.md"
    body = content if content.lstrip().startswith("#") else f"# {title}\n\n{content}"
    path.write_text(body.rstrip() + "\n", "utf-8")
    if open_after:
        _run(["open", str(path)])
    return f"Note saved: {path}"


def write_code(filename: str, code: str, open_after: bool = False) -> str:
    """Save a code file under data/code (any language, by extension)."""
    path = config.CODE_DIR / _slug(filename)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code.rstrip() + "\n", "utf-8")
    if open_after:
        _run(["open", str(path)])
    return f"Code saved: {path} ({len(code.splitlines())} lines)"


def read_file(path: str, max_chars: int = 8000) -> str:
    """Read a text file from disk."""
    p = Path(os.path.expanduser(path))
    if not p.exists():
        return f"not found: {p}"
    try:
        return p.read_text("utf-8", errors="replace")[:max_chars]
    except Exception as e:
        return f"read failed: {e}"


def list_dir(path: str = "~") -> str:
    """List a folder."""
    p = Path(os.path.expanduser(path))
    if not p.is_dir():
        return f"not a folder: {p}"
    items = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
    return "\n".join(("📁 " if i.is_dir() else "   ") + i.name for i in items[:200])


# ---- memory -----------------------------------------------------------------
def remember(key: str, value: str) -> str:
    """Persist a fact about the owner (preferences, projects, people)."""
    _MEM.remember(key, value)
    return f"Remembered {key}."


def recall() -> str:
    """Return everything remembered about the owner."""
    d = _MEM.all()
    return "\n".join(f"{k}: {v}" for k, v in d.items()) or "nothing remembered yet"


def forget(key: str) -> str:
    """Forget a remembered fact."""
    return "Forgotten." if _MEM.forget(key) else "Nothing under that key."


# ---- daily report -----------------------------------------------------------
def _git_activity(since: str) -> list[str]:
    lines = []
    roots = [Path.home() / "Desktop", Path.home()]
    seen: set[Path] = set()
    for root in roots:
        for git in list(root.glob("*/.git"))[:40] + list(root.glob("*/*/.git"))[:60]:
            repo = git.parent
            if repo in seen:
                continue
            seen.add(repo)
            code, out = _run(["git", "-C", str(repo), "log", f"--since={since}", "--pretty=format:%h %s"], timeout=10)
            if code == 0 and out:
                lines.append(f"**{repo.name}**\n" + "\n".join("- " + l for l in out.splitlines()[:12]))
    return lines


def daily_report(date: str = "", extra_notes: str = "") -> str:
    """Compile today's report (git commits, notes, code, system) into data/reports and open it."""
    day = dt.date.fromisoformat(date) if date else dt.date.today()
    since = day.strftime("%Y-%m-%d 00:00")
    day_s = day.strftime("%Y-%m-%d")

    notes = sorted(config.NOTES_DIR.glob(f"{day_s}-*.md"))
    code_files = [p for p in config.CODE_DIR.rglob("*") if p.is_file()
                  and dt.date.fromtimestamp(p.stat().st_mtime) == day]
    git = _git_activity(since)

    md = [f"# Daily Report — {day.strftime('%A, %d %B %Y')}", "",
          f"Prepared by TOOTHLESS for {config.OWNER_NAME}.", ""]
    md += ["## Git activity", ""] + (git or ["- no commits found"]) + [""]
    md += ["## Notes written", ""] + ([f"- {p.name}" for p in notes] or ["- none"]) + [""]
    md += ["## Code written", ""] + ([f"- {p.relative_to(config.CODE_DIR)}" for p in code_files] or ["- none"]) + [""]
    if extra_notes:
        md += ["## Highlights", "", extra_notes, ""]
    md += ["## System", "", system_status(), ""]

    out = config.REPORTS_DIR / f"Daily-Report-{day_s}.md"
    out.write_text("\n".join(md), "utf-8")
    desk = Path.home() / "Desktop" / out.name
    try:
        shutil.copy(out, desk)
    except Exception:
        pass
    _run(["open", str(out)])
    return f"Daily report written: {out} (copy on Desktop). Sections: git={len(git)} repos, notes={len(notes)}, code={len(code_files)}."


# ---- registry ---------------------------------------------------------------
def _spec(name: str, desc: str, props: dict[str, Any], required: list[str]) -> dict:
    return {"name": name, "description": desc,
            "input_schema": {"type": "object", "properties": props, "required": required}}


S = lambda d: {"type": "string", "description": d}  # noqa: E731
B = lambda d: {"type": "boolean", "description": d}  # noqa: E731
I = lambda d: {"type": "integer", "description": d}  # noqa: E731

TOOL_SPECS: list[dict] = [
    _spec("open_app", "Open or focus a macOS application by name (Chrome, VS Code, Terminal, Finder, Notes...).",
          {"name": S("app name")}, ["name"]),
    _spec("open_url", "Open a website / URL in the default browser.", {"url": S("url or domain")}, ["url"]),
    _spec("open_path", "Open a file or folder on disk with its default app.", {"path": S("absolute or ~ path")}, ["path"]),
    _spec("list_apps", "List installed applications.", {}, []),
    _spec("applescript", "Run AppleScript for Mac control (volume, media, windows, Notes/Reminders/Calendar apps).",
          {"script": S("AppleScript source")}, ["script"]),
    _spec("run_shell", "Run a zsh command on the Mac and return output. Use for git, brew, file ops, scripts.",
          {"command": S("shell command")}, ["command"]),
    _spec("notify", "Show a macOS notification banner.", {"title": S("title"), "message": S("body")}, ["title", "message"]),
    _spec("system_status", "CPU / RAM / disk / battery / uptime of this Mac.", {}, []),
    _spec("web_search", "Search the web and get top results with snippets.",
          {"query": S("search query"), "max_results": I("1-10, default 6")}, ["query"]),
    _spec("web_read", "Fetch a web page and return its readable text.", {"url": S("page url")}, ["url"]),
    _spec("write_note", "Save a markdown note (ideas, meeting notes, todo lists, drafts).",
          {"title": S("short title"), "content": S("markdown body"), "open_after": B("open after saving")}, ["title", "content"]),
    _spec("write_code", "Save a code file (choose the extension for the language).",
          {"filename": S("e.g. scraper.py, hero.tsx"), "code": S("full source"), "open_after": B("open after saving")},
          ["filename", "code"]),
    _spec("read_file", "Read a text file.", {"path": S("file path")}, ["path"]),
    _spec("list_dir", "List a folder.", {"path": S("folder path, default ~")}, []),
    _spec("remember", "Store a fact about the owner for future sessions.", {"key": S("short key"), "value": S("fact")},
          ["key", "value"]),
    _spec("recall", "Return all remembered facts.", {}, []),
    _spec("forget", "Delete a remembered fact.", {"key": S("key")}, ["key"]),
    _spec("daily_report", "Compile the daily report (git commits, notes, code, system) and open it.",
          {"date": S("YYYY-MM-DD, default today"), "extra_notes": S("highlights to include")}, []),
]

REGISTRY: dict[str, Callable[..., str]] = {
    "open_app": open_app, "open_url": open_url, "open_path": open_path, "list_apps": list_apps,
    "applescript": applescript, "run_shell": run_shell, "notify": notify, "system_status": system_status,
    "web_search": web_search, "web_read": web_read, "write_note": write_note, "write_code": write_code,
    "read_file": read_file, "list_dir": list_dir, "remember": remember, "recall": recall, "forget": forget,
    "daily_report": daily_report,
}


def call_tool(name: str, args: dict[str, Any]) -> str:
    fn = REGISTRY.get(name)
    if fn is None:
        return f"unknown tool: {name}"
    try:
        return str(fn(**(args or {})))
    except TypeError as e:
        return f"bad arguments for {name}: {e}"
    except Exception as e:
        return f"{name} failed: {e}"


def specs_as_openai() -> list[dict]:
    return [{"type": "function", "function": {"name": s["name"], "description": s["description"],
                                              "parameters": s["input_schema"]}} for s in TOOL_SPECS]


def specs_as_json() -> str:
    return json.dumps(TOOL_SPECS)
