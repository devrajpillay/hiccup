"""TOOTHLESS — central config. Owner identity, palette (the Sherwin-Williams
swatches Dev picked → Iron Man / FRIDAY HUD) and runtime flags. Everything
else imports from here. Secrets live ONLY in .env, never in code."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
NOTES_DIR = DATA / "notes"
REPORTS_DIR = DATA / "reports"
CODE_DIR = DATA / "code"
MEMORY_FILE = DATA / "memory.json"
HISTORY_FILE = DATA / "history.json"
WEB_DIR = ROOT / "web"
ASSETS_DIR = ROOT / "assets"
ENV_FILE = ROOT / ".env"

for d in (NOTES_DIR, REPORTS_DIR, CODE_DIR):
    d.mkdir(parents=True, exist_ok=True)

load_dotenv(ENV_FILE)

# ---- identity ---------------------------------------------------------------
APP_NAME = "TOOTHLESS"
OWNER_NAME = os.getenv("OWNER_NAME", "Dev")
OWNER_EMAIL = os.getenv("OWNER_EMAIL", "")
OWNER_CONTEXT = os.getenv(
    "OWNER_CONTEXT",
    "Dev runs APAR, a creative / marketing agency (Meta ads + creative content). "
    "Works on an Intel Mac. Builds web experiences (Next.js, Three.js) and AI tools.",
)

# ---- palette (Sherwin-Williams picks → HUD) ----------------------------------
PALETTE = {
    "tricorn_black": "#2b2a28",      # SW 6258  base ink
    "cyberspace": "#383e42",          # SW 7076  panel slate
    "loyal_blue": "#15395b",          # SW 6510  deep panel
    "blueblood": "#1c4e8a",           # SW 6966  active blue
    "calypso": "#3f9fc0",             # SW 6950  cyan HUD glow (primary)
    "electric_lime": "#93c13e",       # SW 6921  accent / status ok
    "direct_green": "#3c8c40",        # SW 6924  secondary ok
    "reflective_white": "#f1f1ea",    # SW 7757  text
    "dragon_red": "#e0231a",          # logo red → alert
    "apar_orange": "#ff4d2e",         # APAR brand → highlight
}

# ---- brain ------------------------------------------------------------------
# BRAIN = auto | claude_cli | anthropic | gemini
BRAIN = os.getenv("BRAIN", "auto").strip().lower()
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
CLAUDE_CLI = os.getenv("CLAUDE_CLI", "claude")
CLAUDE_CLI_MODEL = os.getenv("CLAUDE_CLI_MODEL", "")  # blank = CLI default
MAX_TOOL_ROUNDS = int(os.getenv("MAX_TOOL_ROUNDS", "12"))

# ---- agents (heavy-task fan-out) ---------------------------------------------
MIN_AGENTS = max(1, int(os.getenv("MIN_AGENTS", "1")))
MAX_AGENTS = max(MIN_AGENTS, int(os.getenv("MAX_AGENTS", "3")))

# ---- voice ------------------------------------------------------------------
VOICE = os.getenv("VOICE", "Moira")          # macOS `say` voice (Moira = Irish, FRIDAY)
VOICE_RATE = int(os.getenv("VOICE_RATE", "178"))
SPEAK_REPLIES = os.getenv("SPEAK_REPLIES", "1") not in ("0", "false", "no")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "base.en")
WAKE_WORDS = tuple(
    w.strip().lower() for w in os.getenv("WAKE_WORDS", "toothless,hey toothless,okay toothless").split(",") if w.strip()
)
LISTEN_MODE = os.getenv("LISTEN_MODE", "push")   # push | wake | always
MIC_THRESHOLD = float(os.getenv("MIC_THRESHOLD", "0.012"))
SILENCE_SECS = float(os.getenv("SILENCE_SECS", "0.9"))
MAX_UTTERANCE_SECS = float(os.getenv("MAX_UTTERANCE_SECS", "18"))

# ---- window -----------------------------------------------------------------
WINDOW_W = int(os.getenv("WINDOW_W", "1180"))
WINDOW_H = int(os.getenv("WINDOW_H", "740"))
ALWAYS_ON_TOP = os.getenv("ALWAYS_ON_TOP", "0") in ("1", "true", "yes")
DEBUG = os.getenv("DEBUG", "0") in ("1", "true", "yes")


def has_key(name: str) -> bool:
    v = os.getenv(name, "")
    return bool(v and v.strip() and not v.strip().startswith("your_"))
