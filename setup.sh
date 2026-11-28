#!/bin/zsh
# One-shot setup on a fresh Mac: venv, deps, Whisper model, .env, app bundle.
set -e
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
echo "▸ python: $($PY --version)"
[ -d .venv ] || $PY -m venv .venv
. .venv/bin/activate
pip install -q --upgrade pip
pip install -q -r requirements.txt
# faster-whisper without PyAV / onnxruntime (no py3.14 wheels; neither is needed for numpy input)
pip install -q --no-deps faster-whisper
SITE="$(python -c 'import sysconfig;print(sysconfig.get_paths()["purelib"])')"
python -c "import av" 2>/dev/null || cp -R vendor/av_stub/av "$SITE/av"
echo "▸ downloading Whisper model (first run only)…"
python -c "from faster_whisper import WhisperModel as W; W('${WHISPER_MODEL:-base.en}', device='cpu', compute_type='int8'); print('▸ whisper ready')"
[ -f .env ] || cp .env.example .env
mkdir -p data/notes data/reports data/code
python -c "import webview, faster_whisper, anthropic, openai, mcp, sounddevice; print('▸ imports OK')"
./build_app.sh --install
echo
echo "TOOTHLESS installed → /Applications/TOOTHLESS.app"
echo "Brain: run 'claude auth login' (Claude subscription) or put ANTHROPIC_API_KEY / GEMINI_API_KEY in .env"
