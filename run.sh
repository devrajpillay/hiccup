#!/bin/zsh
# Dev-mode launcher: ./run.sh   (logs to terminal)
cd "$(dirname "$0")"
exec ./.venv/bin/python -m toothless "$@"
