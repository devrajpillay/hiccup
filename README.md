# TOOTHLESS

A personal JARVIS / FRIDAY-style AI that runs **natively on your Mac** — voice in, voice out, and real hands:
it opens apps and websites, surfs and reads the web, writes notes and code, compiles your daily report,
remembers things about you, and fans heavy work out to parallel agents. Night Fury class.

<p align="center"><img src="assets/icon-1024.png" width="128" alt="TOOTHLESS"></p>

## What it is

| Layer | Implementation |
|---|---|
| Window | Frameless native WKWebView (pywebview) hosting the FRIDAY-style HUD in `web/index.html` |
| Menu bar | Dragon status item — Show, Listen, Daily report, Wake word, Voice, Quit |
| Ears | Local Whisper (`faster-whisper`, int8 CPU) via `sounddevice`; push-to-talk, wake-word, or always-on |
| Voice | macOS `say` (Moira — Irish, FRIDAY-style) with sentence streaming; ElevenLabs optional |
| Brain | Your **Claude login** (`claude -p`, tools over MCP) → Anthropic API → Gemini, auto-detected |
| Hands | 18 tools in `toothless/tools.py`: apps, URLs, files, AppleScript, shell, web search/read, notes, code, memory, daily report, system status |
| Agents | `spawn_agents` pool, `MIN_AGENTS`…`MAX_AGENTS` in parallel for heavy tasks |

The interface uses a dark liquid-glass style with an animated assistant core. Visual styles live in
`web/glass.css`, and the native bridge and animated glass core live in `web/app.js`.
Conversation and voice controls stay in view; System details reveals telemetry and activity.
The layout expands for conversation, supports reduced motion, and uses local assets without external font requests.

## Install (macOS 12+, Intel or Apple Silicon)

```bash
git clone https://github.com/devrajpillay/TOOTHLESS_AI.git TOOTHLESS
cd TOOTHLESS
./setup.sh
```

`setup.sh` creates `.venv`, installs everything, downloads the Whisper model, creates `.env` from
`.env.example`, and installs **/Applications/TOOTHLESS.app**. Open it from Launchpad / Spotlight and keep it in the Dock.

### Connect your AI

Open **Connections** in the top bar, choose a provider, and click **Save & reconnect**.
API keys and optional models can be saved directly in the app, without a restart. Keys stay in
the local, git-ignored `.env` with owner-only file permissions and are never returned to the UI.
A configured API connection still needs a successful first message to verify remote access.
Claude login checks use local auth status with an eight-second timeout, without a model request.

### Give it a brain (pick one)

1. **Claude subscription (recommended)** — install [Claude Code](https://docs.claude.com/en/docs/claude-code) and run
   `claude auth login`. TOOTHLESS uses it automatically, with your account's usage.
2. **Anthropic API key** — put `ANTHROPIC_API_KEY=…` in `.env`.
3. **Gemini free key** — put `GEMINI_API_KEY=…` in `.env` ([aistudio.google.com/apikey](https://aistudio.google.com/apikey)).

`BRAIN=auto` picks in that order; set `BRAIN=gemini` etc. to force one. **Keys go in `.env` only** — it's git-ignored.

### First run

macOS will ask for **Microphone** access (voice) and **Automation** (controlling apps). Allow both.

## Using it

- **Hold the mic button** or **hold Space** and talk. Release to send. Or just type.
- Say / type things like: *open Chrome* · *search the latest Three.js release and summarise* · *write a note titled Ideas…*
  · *write a Python scraper for…* · *daily report* · *remember that my agency is APAR* · *what's my system status* · *stop*
- **Wake mode** (EARS panel → Wake): always listening, only answers to "Toothless, …".
- Menu-bar dragon works even when the window is hidden (✕ hides; Quit is in the menu).

## Configure

Everything is in `.env` (see `.env.example`): owner name, brain/model, agent min/max, voice + rate, Whisper model
(`base.en` is fast; `small.en` is more accurate), listen mode, wake words, mic threshold, window size.

## Develop

```bash
./run.sh                 # run from terminal with logs
./build_app.sh --install # rebuild the .app after changes
```

```
toothless/
  app.py         window, menu bar, event pump, fast-path commands
  brain.py       Claude-CLI / Anthropic / Gemini backends + streaming tool loop
  tools.py       the hands (tool functions + JSON schemas)
  mcp_server.py  same tools exposed to `claude -p` over MCP
  agents.py      parallel agent pool
  stt.py / tts.py  ears and voice
  persona.py     system prompt · memory.py  facts + history · config.py  settings + palette
web/index.html   interface structure
web/glass.css    responsive liquid-glass styles
web/app.js       native bridge, controls, and canvas core
```

### Notes
- Python 3.14: PyAV and onnxruntime have no wheels yet, so `setup.sh` installs faster-whisper without them
  and drops in `vendor/av_stub` (Whisper is fed numpy audio directly; no VAD filter needed — TOOTHLESS has its own).
- Runtime data (notes, reports, code, memory, logs) lives in `data/`, git-ignored.

Built by Dev with Claude Code.

### Connection regression checks

```bash
.venv/bin/python -m unittest discover -s tests -v
```

### Interface and icon development

- Enter sends; Shift+Enter adds a line; Cmd/Ctrl+K focuses the composer.
- Hold the mic or Space to speak. Release, window blur, and pointer cancellation end capture.
- Escape closes System details or stops the current response. Connections uses its own dialog focus and Escape behavior.
- The app icon artwork is `assets/toothless-glass-master.png`. Its generation prompt is in `assets/icon-prompt.txt`.
- `assets/toothless.icns` contains all standard macOS icon resolutions. The app launcher loads the source from this folder; it does not bundle a second project copy.

For an isolated UI exercise with simulated events (no AI calls, native actions, microphone, or provider changes):

```bash
.venv/bin/python tests/preview_ui.py
# Open http://127.0.0.1:8767
```

The fixture supports streamed replies, new conversations, voice toggles, listening modes, and system details.
