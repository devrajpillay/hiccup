"""TOOTHLESS desktop app — native WKWebView window (pywebview) hosting the HUD,
a menu-bar dragon, ears (Whisper), voice (say/ElevenLabs) and the brain."""
from __future__ import annotations

import datetime as dt
import json
import os
import queue
import re
import subprocess
import threading
import time
from pathlib import Path

import psutil
import webview

from . import config, tools
from .brain import Brain
from .stt import Listener
from .tts import Speaker

_FAST = [
    (re.compile(r"^(stop|quiet|shut up|silence|enough|cancel)\b", re.I), "stop"),
    (re.compile(r"^(daily|today'?s|make (the|a|my)? ?daily) report", re.I), "report"),
    (re.compile(r"^(system )?status\b|^how('s| is) (the|my) (mac|system)", re.I), "status"),
    (re.compile(r"^(clear|reset)( (chat|memory|conversation|history))?$", re.I), "clear"),
    (re.compile(r"^(mute|unmute)( yourself| voice)?$", re.I), "voice"),
]


class Api:
    """Methods callable from the HUD as window.pywebview.api.<name>()."""

    def __init__(self, app: "Toothless"):
        self.app = app

    def ready(self):
        self.app.js_ready()
        return self.state()

    def send(self, text: str):
        self.app.handle_text(str(text or "").strip(), "text")
        return True

    def ptt(self, on: bool):
        if on:
            self.app.speaker.stop()
            self.app.listener.ptt_start()
        else:
            self.app.listener.ptt_stop()
        return True

    def set_mode(self, mode: str):
        return self.app.listener.set_mode(mode)

    def stop(self):
        self.app.speaker.stop()
        self.app.brain.cancel()
        self.app.emit("status", {"text": "idle"})
        return True

    def toggle_voice(self):
        return self.app.speaker.toggle()

    def toggle_mute(self):
        self.app.listener.muted = not self.app.listener.muted
        return self.app.listener.muted

    def quick(self, action: str):
        self.app.quick(action)
        return True

    def state(self):
        return self.app.state()

    def win(self, action: str):
        w = self.app.window
        if not w:
            return False
        if action == "min":
            w.minimize()
        elif action == "hide":
            w.hide()
        elif action == "top":
            w.on_top = not w.on_top
            return w.on_top
        elif action == "quit":
            self.app.quit()
        return True

    def connection_settings(self):
        provider = config.BRAIN
        key = {"anthropic": "ANTHROPIC_API_KEY", "gemini": "GEMINI_API_KEY"}.get(provider)
        model = {"anthropic": config.ANTHROPIC_MODEL, "gemini": config.GEMINI_MODEL,
                 "claude_cli": config.CLAUDE_CLI_MODEL}.get(provider, "")
        return {"provider": provider, "model": model, "has_key": bool(key and config.has_key(key))}

    def connect(self, provider: str, key: str = "", model: str = ""):
        from dotenv import set_key
        if provider not in ("auto", "claude_cli", "anthropic", "gemini"):
            return {"ok": False, "message": "Choose a supported provider."}
        key, model = key.strip(), model.strip()
        if any(c in key + model for c in "\r\n\x00") or len(model) > 200:
            return {"ok": False, "message": "Use a single-line key and model name."}
        brain = self.app.brain
        if not brain._lock.acquire(blocking=False):
            return {"ok": False, "message": "Wait for the current response to finish, then reconnect."}
        try:
            values = {"BRAIN": provider}
            if key and provider in ("anthropic", "gemini"):
                values["ANTHROPIC_API_KEY" if provider == "anthropic" else "GEMINI_API_KEY"] = key
            model_key = {"anthropic": "ANTHROPIC_MODEL", "gemini": "GEMINI_MODEL",
                         "claude_cli": "CLAUDE_CLI_MODEL"}.get(provider)
            if model and model_key:
                values[model_key] = model
            config.ENV_FILE.touch(mode=0o600, exist_ok=True)
            config.ENV_FILE.chmod(0o600)
            for name, value in values.items():
                set_key(str(config.ENV_FILE), name, value)
                os.environ[name] = value
                if hasattr(config, name):
                    setattr(config, name, value)
            self.app.emit("status", {"text": "linking brain"})
            brain.boot()
            ok = brain.backend is not None
            return {"ok": ok, "message": (
                "Connection configured. Send a message to verify provider access." if ok else
                "No connection available. Add an API key, or sign in with claude auth login and reconnect.")}
        except Exception:
            return {"ok": False, "message": "Unable to save or initialize the connection. Check configuration and try again."}
        finally:
            self.app.emit("status", {"text": "idle"})
            brain._lock.release()

    def open_env(self):
        tools.open_path(str(config.ENV_FILE))
        return True

    def open_folder(self, which: str = "data"):
        tools.open_path(str({"data": config.DATA, "notes": config.NOTES_DIR, "reports": config.REPORTS_DIR,
                             "code": config.CODE_DIR}.get(which, config.DATA)))
        return True

    def history(self):
        return self.app.brain.history.recent(30)

    def memory(self):
        return self.app.brain.memory.all()


class Toothless:
    def __init__(self):
        self.window: webview.Window | None = None
        self._ready = False
        self._q: queue.Queue[dict] = queue.Queue()
        self.brain = Brain(self.emit)
        self.speaker = Speaker(self.emit)
        self.listener = Listener(self.emit, lambda t: self.handle_text(t, "voice"))
        self._status = "booting"
        self._agents = {"active": 0, "total": 0}
        self._menubar = None

    # ---- events → HUD -------------------------------------------------------
    def emit(self, kind: str, payload: dict) -> None:
        if kind == "token":
            self.speaker.feed(payload.get("text", ""))
        elif kind == "done":
            self.speaker.flush()
        elif kind == "speaking":
            self.listener.paused = bool(payload.get("on"))
        elif kind == "status":
            self._status = payload.get("text", self._status)
        elif kind == "agents":
            self._agents = {"active": payload.get("active", 0), "total": payload.get("total", 0)}
        self._q.put({"kind": kind, **payload})

    def _pump(self) -> None:
        """Batch events to the webview at ~30 fps (never block audio / brain threads)."""
        while True:
            first = self._q.get()
            batch = [first]
            t0 = time.time()
            while time.time() - t0 < 0.03:
                try:
                    batch.append(self._q.get_nowait())
                except queue.Empty:
                    time.sleep(0.005)
            if self.window and self._ready:
                try:
                    self.window.evaluate_js("window.TOOTHLESS&&TOOTHLESS.batch(%s)" % json.dumps(batch))
                except Exception:
                    pass
            else:
                # not ready yet: keep only non-level events for replay
                for ev in batch:
                    if ev["kind"] != "level":
                        self._backlog.append(ev)

    _backlog: list[dict] = []

    def js_ready(self) -> None:
        self._ready = True
        if self._backlog and self.window:
            try:
                self.window.evaluate_js("window.TOOTHLESS&&TOOTHLESS.batch(%s)" % json.dumps(self._backlog))
            except Exception:
                pass
            self._backlog = []

    # ---- input --------------------------------------------------------------
    def handle_text(self, text: str, source: str) -> None:
        if not text:
            return
        for rx, action in _FAST:
            if rx.search(text):
                self.emit("user", {"text": text, "source": source})
                self.quick(action)
                return
        if self.brain.busy:
            self.brain.cancel()
        self.speaker.stop()
        threading.Thread(target=self._ask, args=(text, source), daemon=True).start()

    def _ask(self, text: str, source: str) -> None:
        self.emit("user", {"text": text, "source": source})
        self.brain.ask(text)
        self.emit("status", {"text": "idle"})

    def quick(self, action: str) -> None:
        def say_and_log(msg: str):
            self.emit("assistant", {"text": msg})
            self.speaker.say(msg)

        if action == "stop":
            self.speaker.stop(); self.brain.cancel(); self.emit("status", {"text": "idle"})
        elif action == "report":
            self.emit("tool_start", {"tool": "daily_report", "args": {}})
            out = tools.daily_report()
            self.emit("tool_end", {"tool": "daily_report", "result": out})
            say_and_log("Daily report is on your Desktop, Dev.")
        elif action == "status":
            out = tools.system_status()
            self.emit("tool_end", {"tool": "system_status", "result": out})
            say_and_log(out.replace("·", ","))
        elif action == "clear":
            self.brain.reset()
            self.emit("clear", {})
            say_and_log("Fresh slate.")
        elif action == "voice":
            on = self.speaker.toggle()
            self.emit("voice", {"on": on})
            if on:
                say_and_log("Voice back on.")
        elif action == "listen":
            if self.listener._capturing:
                self.listener.ptt_stop()
            else:
                self.speaker.stop(); self.listener.ptt_start()
        elif action == "greet":
            h = dt.datetime.now().hour
            part = "morning" if h < 12 else "afternoon" if h < 17 else "evening"
            say_and_log(f"Toothless online. Good {part}, {config.OWNER_NAME}. What are we building?")

    # ---- state for the HUD --------------------------------------------------
    def state(self) -> dict:
        vm = psutil.virtual_memory()
        bat = psutil.sensors_battery()
        du = psutil.disk_usage("/")
        return {
            "owner": config.OWNER_NAME, "status": self._status, "brain": self.brain.mode,
            "model": self.brain.model_label(), "agents": {**self._agents, "min": config.MIN_AGENTS, "max": config.MAX_AGENTS},
            "stt": {"ready": self.listener.ready, "model": config.WHISPER_MODEL, "mode": self.listener.mode,
                    "muted": self.listener.muted, "mic": self.listener._stream is not None},
            "voice": {"on": self.speaker.enabled, "name": config.VOICE, "speaking": self.speaker.speaking},
            "sys": {"cpu": psutil.cpu_percent(interval=None), "ram": vm.percent, "disk": 100 - du.free / du.total * 100,
                    "diskFree": round(du.free / 2**30, 1), "bat": bat.percent if bat else None,
                    "plugged": bool(bat and bat.power_plugged)},
            "memory": len(self.brain.memory.all()), "palette": config.PALETTE,
            "time": dt.datetime.now().strftime("%H:%M:%S"),
        }

    # ---- lifecycle ----------------------------------------------------------
    def boot(self) -> None:
        threading.Thread(target=self._pump, daemon=True, name="hud-pump").start()
        psutil.cpu_percent(interval=None)
        try:
            from PyObjCTools import AppHelper
            AppHelper.callAfter(self._install_menubar)
        except Exception as e:
            self.emit("error", {"text": f"menubar: {e}"})
        self.emit("status", {"text": "linking brain"})
        with self.brain._lock:
            self.brain.boot()
        self.emit("status", {"text": "idle"})
        self.quick("greet")

    def _install_menubar(self) -> None:
        from AppKit import (NSApp, NSImage, NSMenu, NSMenuItem, NSStatusBar, NSVariableStatusItemLength)
        from Foundation import NSObject

        app = self

        class MenuTarget(NSObject):
            def show_(self, sender):
                app.show()

            def listen_(self, sender):
                app.show(); app.quick("listen")

            def report_(self, sender):
                app.quick("report")

            def wake_(self, sender):
                mode = "push" if app.listener.mode != "push" else "wake"
                app.listener.set_mode(mode)
                sender.setTitle_("Wake word: ON" if mode == "wake" else "Wake word: OFF")
                app.emit("stt", {"ready": app.listener.ready, "model": config.WHISPER_MODEL, "mode": mode})

            def voice_(self, sender):
                on = app.speaker.toggle()
                sender.setTitle_("Voice: ON" if on else "Voice: OFF")
                app.emit("voice", {"on": on})

            def quit_(self, sender):
                app.quit()

        self._menu_target = MenuTarget.alloc().init()
        item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
        img = NSImage.alloc().initWithContentsOfFile_(str(config.ASSETS_DIR / "menubar@2x.png"))
        if img:
            img.setTemplate_(True)
            img.setSize_((18, 18))
            item.button().setImage_(img)
        else:
            item.button().setTitle_("🐉")
        menu = NSMenu.alloc().init()
        entries = [("Show TOOTHLESS", "show:", "t"), ("Listen (push-to-talk)", "listen:", "l"),
                   ("Daily report", "report:", "r"),
                   ("Wake word: ON" if self.listener.mode == "wake" else "Wake word: OFF", "wake:", "w"),
                   ("Voice: ON" if self.speaker.enabled else "Voice: OFF", "voice:", "v"), None,
                   ("Quit TOOTHLESS", "quit:", "q")]
        for e in entries:
            if e is None:
                menu.addItem_(NSMenuItem.separatorItem()); continue
            mi = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(e[0], e[1], e[2])
            mi.setTarget_(self._menu_target)
            menu.addItem_(mi)
        item.setMenu_(menu)
        self._menubar = item
        icon = NSImage.alloc().initWithContentsOfFile_(str(config.ASSETS_DIR / "icon-1024.png"))
        if icon:
            NSApp.setApplicationIconImage_(icon)

    def show(self) -> None:
        if self.window:
            try:
                self.window.show()
                self.window.restore()
            except Exception:
                pass
        try:
            from AppKit import NSApp
            from PyObjCTools import AppHelper
            AppHelper.callAfter(lambda: NSApp.activateIgnoringOtherApps_(True))
        except Exception:
            pass

    def quit(self) -> None:
        self.speaker.stop()
        try:
            if self.window:
                self.window.destroy()
        finally:
            import os
            os._exit(0)

    def run(self) -> None:
        self.window = webview.create_window(
            config.APP_NAME, url=str(config.WEB_DIR / "index.html"), js_api=Api(self),
            width=config.WINDOW_W, height=config.WINDOW_H, min_size=(960, 620),
            frameless=True, easy_drag=False, background_color="#0b111c", on_top=config.ALWAYS_ON_TOP,
            text_select=True,
        )
        # closing the window hides it; the dragon stays in the menu bar
        self.window.events.closing += lambda: (self.window.hide(), False)[1]
        webview.start(self.boot, debug=config.DEBUG, private_mode=False)


def main() -> None:
    Toothless().run()
