"""TOOTHLESS brain — one streaming interface over three backends.

  claude_cli  →  `claude -p` (your Claude login; tools via the TOOTHLESS MCP server)
  anthropic   →  Anthropic Messages API + local tool loop
  gemini      →  Gemini (OpenAI-compatible endpoint) + local tool loop

Every backend emits HUD events through `emit(kind, payload)`:
  status · token · tool_start · tool_end · agents · done · error
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Callable

from . import config, tools
from .memory import History, Memory
from .persona import system_prompt

Emit = Callable[[str, dict], None]


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def find_claude_cli() -> str | None:
    cands = [config.CLAUDE_CLI, "/usr/local/bin/claude", "/opt/homebrew/bin/claude",
             str(Path.home() / ".local/bin/claude"), str(Path.home() / ".claude/local/claude"), str(Path.home() / ".npm-global/bin/claude")]
    for c in cands:
        p = shutil.which(c) if "/" not in c else (c if os.access(c, os.X_OK) else None)
        if p:
            return p
    return None


def _clean_env() -> dict:
    env = dict(os.environ)
    for k in list(env):
        if k.startswith("CLAUDECODE") or k.startswith("CLAUDE_CODE"):
            env.pop(k, None)
    env["PATH"] = "/usr/local/bin:/opt/homebrew/bin:" + env.get("PATH", "/usr/bin:/bin")
    return env


def claude_cli_logged_in(timeout: int = 8) -> bool:
    """Check local authentication without sending a paid model request."""
    exe = find_claude_cli()
    if not exe:
        return False
    try:
        p = subprocess.run([exe, "auth", "status", "--json"],
                           capture_output=True, text=True, timeout=timeout, env=_clean_env())
        return p.returncode == 0 and json.loads(p.stdout).get("loggedIn") is True
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return False


def resolve_brain(emit: Emit | None = None) -> str:
    """Pick a backend: explicit BRAIN wins; auto = claude_cli > anthropic > gemini."""
    want = config.BRAIN
    if want in ("claude_cli", "anthropic", "gemini"):
        if want == "claude_cli":
            return want if claude_cli_logged_in() else "offline"
        key = "ANTHROPIC_API_KEY" if want == "anthropic" else "GEMINI_API_KEY"
        return want if config.has_key(key) else "offline"
    if find_claude_cli() and claude_cli_logged_in():
        return "claude_cli"
    if config.has_key("ANTHROPIC_API_KEY"):
        return "anthropic"
    if config.has_key("GEMINI_API_KEY"):
        return "gemini"
    return "offline"


def _strip_for_speech(text: str) -> str:
    return text


# --------------------------------------------------------------------------- #
# base
# --------------------------------------------------------------------------- #
class _Backend:
    name = "base"

    def __init__(self, emit: Emit, memory: Memory):
        self.emit = emit
        self.memory = memory
        self._cancel = threading.Event()
        self.agents = None  # set by Brain

    def cancel(self):
        self._cancel.set()

    def ask(self, text: str, history: list[dict]) -> str:  # pragma: no cover
        raise NotImplementedError

    # ---- local tool execution (API backends + agents) ------------------------
    def _tool_specs(self) -> list[dict]:
        specs = list(tools.TOOL_SPECS)
        specs.append({
            "name": "spawn_agents",
            "description": (f"Fan out independent sub-tasks to parallel TOOTHLESS agents "
                            f"({config.MIN_AGENTS}-{config.MAX_AGENTS} at once). Each agent has all tools. "
                            "Use for heavy work with 2+ separable parts (research several topics, build several files...)."),
            "input_schema": {"type": "object",
                             "properties": {"tasks": {"type": "array", "items": {"type": "string"},
                                                      "description": "one self-contained instruction per agent"}},
                             "required": ["tasks"]},
        })
        return specs

    def _run_tool(self, name: str, args: dict) -> str:
        self.emit("tool_start", {"tool": name, "args": args})
        if name == "spawn_agents" and self.agents is not None:
            out = self.agents.run(args.get("tasks") or [])
        else:
            out = tools.call_tool(name, args)
        self.emit("tool_end", {"tool": name, "result": out[:400]})
        return out


# --------------------------------------------------------------------------- #
# Anthropic API
# --------------------------------------------------------------------------- #
class AnthropicBackend(_Backend):
    name = "anthropic"

    def __init__(self, emit: Emit, memory: Memory):
        super().__init__(emit, memory)
        import anthropic
        self.client = anthropic.Anthropic()

    def ask(self, text: str, history: list[dict]) -> str:
        self._cancel.clear()
        msgs = [{"role": h["role"], "content": h["text"]} for h in history if h["text"].strip()]
        msgs.append({"role": "user", "content": text})
        final_text = ""
        for _ in range(config.MAX_TOOL_ROUNDS):
            if self._cancel.is_set():
                break
            self.emit("status", {"text": "thinking"})
            with self.client.messages.stream(model=config.ANTHROPIC_MODEL, max_tokens=2048,
                                             system=system_prompt(self.memory), messages=msgs,
                                             tools=self._tool_specs()) as stream:
                for ev in stream:
                    if self._cancel.is_set():
                        break
                    if ev.type == "content_block_delta" and getattr(ev.delta, "type", "") == "text_delta":
                        self.emit("token", {"text": ev.delta.text})
                        final_text += ev.delta.text
                msg = stream.get_final_message()
            msgs.append({"role": "assistant", "content": msg.content})
            tool_uses = [b for b in msg.content if b.type == "tool_use"]
            if not tool_uses or msg.stop_reason != "tool_use":
                break
            results = []
            for tu in tool_uses:
                out = self._run_tool(tu.name, tu.input or {})
                results.append({"type": "tool_result", "tool_use_id": tu.id, "content": out})
            msgs.append({"role": "user", "content": results})
            final_text += "\n" if final_text else ""
        return final_text.strip()


# --------------------------------------------------------------------------- #
# Gemini via OpenAI-compatible endpoint
# --------------------------------------------------------------------------- #
class GeminiBackend(_Backend):
    name = "gemini"

    def __init__(self, emit: Emit, memory: Memory):
        super().__init__(emit, memory)
        from openai import OpenAI
        self.client = OpenAI(api_key=os.getenv("GEMINI_API_KEY"),
                             base_url="https://generativelanguage.googleapis.com/v1beta/openai/")

    def ask(self, text: str, history: list[dict]) -> str:
        self._cancel.clear()
        msgs = [{"role": "system", "content": system_prompt(self.memory)}]
        msgs += [{"role": h["role"], "content": h["text"]} for h in history if h["text"].strip()]
        msgs.append({"role": "user", "content": text})
        final_text = ""
        for _ in range(config.MAX_TOOL_ROUNDS):
            if self._cancel.is_set():
                break
            self.emit("status", {"text": "thinking"})
            stream = self.client.chat.completions.create(model=config.GEMINI_MODEL, messages=msgs,
                                                         tools=tools.specs_as_openai() + [self._spawn_spec()],
                                                         stream=True)
            content, calls = "", {}
            for chunk in stream:
                if self._cancel.is_set():
                    break
                if not chunk.choices:
                    continue
                d = chunk.choices[0].delta
                if d.content:
                    content += d.content
                    final_text += d.content
                    self.emit("token", {"text": d.content})
                for tc in d.tool_calls or []:
                    slot = calls.setdefault(tc.index, {"id": tc.id or "", "name": "", "args": ""})
                    if tc.id:
                        slot["id"] = tc.id
                    if tc.function and tc.function.name:
                        slot["name"] += tc.function.name
                    if tc.function and tc.function.arguments:
                        slot["args"] += tc.function.arguments
            if not calls:
                break
            tc_list = [{"id": c["id"] or f"call_{i}", "type": "function",
                        "function": {"name": c["name"], "arguments": c["args"] or "{}"}} for i, c in calls.items()]
            msgs.append({"role": "assistant", "content": content or None, "tool_calls": tc_list})
            for tc in tc_list:
                try:
                    args = json.loads(tc["function"]["arguments"] or "{}")
                except json.JSONDecodeError:
                    args = {}
                out = self._run_tool(tc["function"]["name"], args)
                msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": out})
        return final_text.strip()

    def _spawn_spec(self) -> dict:
        s = self._tool_specs()[-1]
        return {"type": "function", "function": {"name": s["name"], "description": s["description"],
                                                 "parameters": s["input_schema"]}}


# --------------------------------------------------------------------------- #
# Claude Code CLI (your Claude login)
# --------------------------------------------------------------------------- #
class ClaudeCLIBackend(_Backend):
    """Runs `claude -p` with stream-json. Tools = Claude Code's own (WebSearch, WebFetch,
    Bash, Read/Write...) + TOOTHLESS tools exposed over MCP. Session is resumed
    between turns so Claude keeps the conversation."""
    name = "claude_cli"

    ALLOWED = ["mcp__toothless", "mcp__toothless__*", "WebSearch", "WebFetch", "Bash", "Read", "Write", "Edit",
               "Glob", "Grep", "Agent"]

    def __init__(self, emit: Emit, memory: Memory):
        super().__init__(emit, memory)
        self.exe = find_claude_cli()
        if not self.exe:
            raise RuntimeError("claude CLI not found")
        self.session_id: str | None = None
        self.mcp_config = config.DATA / "mcp.json"
        self.mcp_config.write_text(json.dumps({"mcpServers": {"toothless": {
            "command": str(Path(config.ROOT / ".venv/bin/python")),
            "args": ["-m", "toothless.mcp_server"],
            "cwd": str(config.ROOT),
            "env": {"PYTHONPATH": str(config.ROOT)},
        }}}, indent=2))
        self._proc: subprocess.Popen | None = None

    def cancel(self):
        super().cancel()
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except Exception:
                pass

    def _cmd(self, prompt: str, resume: bool) -> list[str]:
        cmd = [self.exe, "-p", prompt, "--output-format", "stream-json", "--verbose",
               "--include-partial-messages",
               "--append-system-prompt", system_prompt(self.memory),
               "--mcp-config", str(self.mcp_config),
               "--allowedTools", *self.ALLOWED,
               "--permission-mode", "acceptEdits",
               "--max-turns", str(config.MAX_TOOL_ROUNDS + 4)]
        if config.CLAUDE_CLI_MODEL:
            cmd += ["--model", config.CLAUDE_CLI_MODEL]
        if resume and self.session_id:
            cmd += ["--resume", self.session_id]
        return cmd

    def ask(self, text: str, history: list[dict], resume: bool = True) -> str:
        self._cancel.clear()
        self.emit("status", {"text": "thinking"})
        final = ""
        streamed = ""
        try:
            self._proc = subprocess.Popen(self._cmd(text, resume), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                          text=True, env=_clean_env(), cwd=str(Path.home()))
        except Exception as e:
            self.emit("error", {"text": f"claude launch failed: {e}"})
            return ""
        assert self._proc.stdout
        for line in self._proc.stdout:
            if self._cancel.is_set():
                break
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            t = ev.get("type")
            if t == "system" and ev.get("session_id"):
                self.session_id = ev["session_id"]
            elif t == "stream_event":
                inner = ev.get("event", {})
                if inner.get("type") == "content_block_delta":
                    d = inner.get("delta", {})
                    if d.get("type") == "text_delta" and d.get("text"):
                        streamed += d["text"]
                        self.emit("token", {"text": d["text"]})
            elif t == "assistant":
                for block in ev.get("message", {}).get("content", []):
                    if block.get("type") == "tool_use":
                        name = block.get("name", "")
                        args = block.get("input", {})
                        pretty = name.replace("mcp__toothless__", "")
                        self.emit("tool_start", {"tool": pretty, "args": args})
                        if pretty == "spawn_agents":
                            n = len(args.get("tasks") or [])
                            self.emit("agents", {"active": min(n, config.MAX_AGENTS), "total": n})
            elif t == "user":
                for block in ev.get("message", {}).get("content", []):
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        c = block.get("content")
                        if isinstance(c, list):
                            c = " ".join(x.get("text", "") for x in c if isinstance(x, dict))
                        self.emit("tool_end", {"tool": "", "result": str(c or "")[:400]})
                self.emit("agents", {"active": 0, "total": 0})
            elif t == "result":
                if ev.get("session_id"):
                    self.session_id = ev["session_id"]
                final = ev.get("result") or ""
                if ev.get("is_error"):
                    self.emit("error", {"text": final[:300]})
        self._proc.wait(timeout=5) if self._proc.poll() is None else None
        err = (self._proc.stderr.read() if self._proc.stderr else "") or ""
        if not final and not streamed:
            if "not logged in" in err.lower() or "login" in err.lower():
                self.emit("error", {"text": "Claude CLI is not logged in. Run `claude auth login` in Terminal."})
                return "I can't reach Claude yet, Dev. Run claude auth login in Terminal, then talk to me again."
            if err.strip():
                self.emit("error", {"text": err.strip()[:300]})
        return (final or streamed).strip()


# --------------------------------------------------------------------------- #
# Brain facade
# --------------------------------------------------------------------------- #
class Brain:
    def __init__(self, emit: Emit):
        self.emit = emit
        self.memory = Memory()
        self.history = History()
        self.mode = "offline"
        self.backend: _Backend | None = None
        self._lock = threading.Lock()
        self.busy = False

    def boot(self):
        from .agents import AgentPool
        self.backend = None
        self.mode = resolve_brain(self.emit)
        try:
            if self.mode == "claude_cli":
                self.backend = ClaudeCLIBackend(self.emit, self.memory)
            elif self.mode == "anthropic":
                self.backend = AnthropicBackend(self.emit, self.memory)
            elif self.mode == "gemini":
                self.backend = GeminiBackend(self.emit, self.memory)
        except Exception as e:
            self.emit("error", {"text": f"brain init failed: {e}"})
            self.backend, self.mode = None, "offline"
        if self.backend:
            self.backend.agents = AgentPool(self._agent_worker, self.emit)
        self.emit("brain", {"mode": self.mode, "model": self.model_label()})

    def model_label(self) -> str:
        return {"claude_cli": config.CLAUDE_CLI_MODEL or "claude (login)", "anthropic": config.ANTHROPIC_MODEL,
                "gemini": config.GEMINI_MODEL}.get(self.mode, "offline")

    def _agent_worker(self, task: str) -> str:
        """A fresh, history-less backend instance for one sub-task."""
        quiet: Emit = lambda k, p: None  # agents don't stream tokens to the HUD
        if self.mode == "anthropic":
            b = AnthropicBackend(quiet, self.memory)
        elif self.mode == "gemini":
            b = GeminiBackend(quiet, self.memory)
        elif self.mode == "claude_cli":
            b = ClaudeCLIBackend(quiet, self.memory)
            return b.ask("You are a TOOTHLESS sub-agent. Do this task fully using tools, then reply with a concise "
                         "result (facts, file paths, links). Task: " + task, [], resume=False)
        else:
            return "offline"
        return b.ask("You are a TOOTHLESS sub-agent. Do this task fully using tools, then reply with a concise "
                     "result (facts, file paths, links). Task: " + task, [])

    def ask(self, text: str) -> str:
        if not self.backend:
            reply = "Open Connections to choose your AI provider, then Save & reconnect. Local system controls still work."
            self.emit("done", {"text": reply})
            return reply
        with self._lock:
            self.busy = True
            self.history.add("user", text)
            try:
                reply = self.backend.ask(text, self.history.recent(12)[:-1])
            except Exception as e:
                self.emit("error", {"text": str(e)[:300]})
                reply = f"Something broke on my side, Dev: {str(e)[:120]}"
            finally:
                self.busy = False
            if reply:
                self.history.add("assistant", reply)
            self.emit("done", {"text": reply})
            return reply

    def cancel(self):
        if self.backend:
            self.backend.cancel()

    def reset(self):
        self.history.clear()
        if isinstance(self.backend, ClaudeCLIBackend):
            self.backend.session_id = None
