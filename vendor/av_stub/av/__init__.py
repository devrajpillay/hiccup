"""TOOTHLESS shim: PyAV has no wheel for Python 3.14 on macOS. faster-whisper only
imports `av` for decode_audio() (file decoding); TOOTHLESS feeds numpy audio directly.
setup.sh copies this package into the venv's site-packages."""
class _Missing:
    def __getattr__(self, name):
        raise ImportError("PyAV is not installed — TOOTHLESS passes numpy audio to Whisper instead of files.")
    def __call__(self, *a, **k):
        raise ImportError("PyAV is not installed — TOOTHLESS passes numpy audio to Whisper instead of files.")
audio = _Missing()
error = type("error", (), {"InvalidDataError": Exception})
def open(*a, **k):
    raise ImportError("PyAV is not installed.")
