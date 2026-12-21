# -*- coding: utf-8 -*-
"""Drive local coding agents over the Agent Client Protocol (ACP).

Wire format: JSON-RPC 2.0, one UTF-8 object per line on the child's stdio,
protocol version 1 (the latest stable one; v2 exists upstream but is preview-only).

Permission policy: `session/request_permission` is auto-approved with the first
`allow_once` / `allow_always` option the agent offers, so a headless panel never
hangs on a prompt. Override `_answer_permission` to be more selective.
Unsupported inbound requests get a JSON-RPC error, never silence: an ignored
request hangs the agent.

`fs/write_text_file` is refused unless the path resolves under the panel's root.
`fs/read_text_file` is honoured, including `line` / `limit`.
"""
import itertools
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
from concurrent.futures import Future, TimeoutError
from pathlib import Path

PROTOCOL_VERSION = 1
INITIALIZE_TIMEOUT = 120.0
PROMPT_TIMEOUT = 600.0
METHOD_NOT_FOUND = -32601
INTERNAL_ERROR = -32603

# Checked against agentclientprotocol.com/get-started/agents on 2026-12-20.
# @zed-industries/claude-code-acp was renamed to claude-agent-acp (its GitHub repo is
# gone); Codex's adapter is @agentclientprotocol/codex-acp, not a Zed package.
PRESETS = {
    "claude-code": ["npx", "-y", "@zed-industries/claude-agent-acp"],
    "baocode": ["npx", "-y", "@zed-industries/claude-agent-acp"],
    "opencode": ["opencode", "acp"],
    "codex": ["npx", "-y", "@agentclientprotocol/codex-acp"],
    "gemini": ["gemini", "--acp"],
}

# Binaries each preset needs on PATH: the command itself plus what an adapter
# spawns underneath (the Claude adapter runs the local `claude` CLI).
NEEDS = {
    "claude-code": ["npx", "claude"],
    "baocode": ["npx", "claude"],
    "opencode": ["opencode"],
    "codex": ["npx"],
    "gemini": ["gemini"],
}


class _RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


class AgentPanel:
    def __init__(self):
        self.root = os.getcwd()
        self.selected = next(iter(PRESETS))
        # Set by the UI; invoked on the stdout reader thread, so it must only queue.
        self.on_update = None
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._ids = itertools.count(1)
        self._pending = {}
        self._proc = None
        self._session = None
        self._busy = False

    # -- public API ---------------------------------------------------------

    def set_root(self, root: str):
        self.root = os.path.abspath(root)
        # A session's cwd is fixed at session/new, so a new root needs a new session.
        if self._proc is not None:
            self.shutdown()
            self._start()

    def select(self, name: str) -> dict:
        if name not in PRESETS:
            raise ValueError(f"unknown agent: {name}")
        self.shutdown()
        self.selected = name
        return self.status()

    def status(self) -> dict:
        agents = []
        for name, argv in PRESETS.items():
            needs = NEEDS.get(name, argv[:1])
            missing = [bin for bin in needs if shutil.which(bin) is None]
            agents.append({
                "name": name,
                "command": " ".join(argv),
                "available": not missing,
                "missing": missing,
            })
        return {
            "agents": agents,
            "selected": self.selected,
            "session": self._session is not None,
            "busy": self._busy,
        }

    def send(self, text: str) -> dict:
        chunks = []
        try:
            if self._proc is None:
                self._start()
            self._busy = True
            future = self._request(
                "session/prompt",
                {"sessionId": self._session, "prompt": [{"type": "text", "text": text}]},
                chunks,
            )
            try:
                future.result(PROMPT_TIMEOUT)
            except TimeoutError:
                self._notify("session/cancel", {"sessionId": self._session})
                return {"ok": False, "text": "".join(chunks), "error": "timeout"}
            return {"ok": True, "text": "".join(chunks), "error": None}
        except _RpcError as e:
            return {"ok": False, "text": "".join(chunks), "error": e.message}
        except OSError as e:
            # Process boundary: a missing command or a broken pipe surfaces here.
            return {"ok": False, "text": "".join(chunks), "error": str(e)}
        finally:
            self._busy = False

    def shutdown(self):
        proc = self._proc
        if proc is None:
            return
        if self._busy:
            self._write({"jsonrpc": "2.0", "method": "session/cancel",
                         "params": {"sessionId": self._session}})
        self._proc = None
        self._session = None
        self._kill(proc)
        self._fail_pending("agent stopped")
        for pipe in (proc.stdin, proc.stdout):
            try:
                pipe.close()
            except OSError:
                pass
        proc.wait()

    # -- process and session ------------------------------------------------

    def _start(self):
        argv = list(PRESETS[self.selected])
        # On Windows npx resolves to npx.CMD, which CreateProcess won't find by bare
        # name: hand Popen the full path instead.
        argv[0] = shutil.which(argv[0]) or argv[0]
        with open(self._log_path(self.selected), "w", encoding="utf-8") as log:
            self._proc = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=log,
                cwd=self.root,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
            )
        threading.Thread(target=self._read_loop, args=(self._proc,), daemon=True).start()
        self._initialize()
        reply = self._request("session/new", {"cwd": self.root, "mcpServers": []}).result(INITIALIZE_TIMEOUT)
        self._session = reply["sessionId"]

    def _initialize(self):
        reply = self._request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "clientCapabilities": {
                "fs": {"readTextFile": True, "writeTextFile": False},
                "terminal": False,
            },
            "clientInfo": {"name": "paper-project-viewer", "version": "0.1.0"},
        }).result(INITIALIZE_TIMEOUT)
        auth_methods = reply.get("authMethods") or []
        if auth_methods:
            self._request("authenticate", {"methodId": auth_methods[0]["id"]}).result(INITIALIZE_TIMEOUT)

    @staticmethod
    def _log_path(agent: str) -> Path:
        folder = Path(os.environ.get("TEMP") or os.environ.get("TMPDIR") or ".").resolve() / "paper-project-viewer"
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"acp-{agent}.log"

    @staticmethod
    def _kill(proc):
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           capture_output=True, check=False)
            return
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()

    # -- JSON-RPC -----------------------------------------------------------

    def _request(self, method, params, chunks=None) -> Future:
        request_id = next(self._ids)
        future = Future()
        with self._lock:
            self._pending[request_id] = (future, chunks)
        self._write({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        return future

    def _notify(self, method, params):
        self._write({"jsonrpc": "2.0", "method": method, "params": params})

    def _write(self, message):
        if self._proc is None or self._proc.stdin is None:
            return
        try:
            with self._write_lock:
                self._proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
                self._proc.stdin.flush()
        except (BrokenPipeError, OSError):
            self._fail_pending("agent pipe closed")

    def _read_loop(self, proc):
        for line in proc.stdout:
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                logging.warning("acp: non-JSON line from %s: %r", self.selected, line[:200])
                continue
            self._dispatch(message)
            if self._proc is not proc:
                return
        self._fail_pending(f"{self.selected} closed stdout")

    def _dispatch(self, message):
        method = message.get("method")
        if method is not None and message.get("id") is not None:
            self._answer(message)
            return
        if "id" in message:
            with self._lock:
                entry = self._pending.pop(message["id"], None)
            future = entry[0] if entry else None
            if future is None:
                return
            if "error" in message:
                future.set_exception(_RpcError(message["error"].get("code"), message["error"].get("message", "")))
            else:
                future.set_result(message.get("result") or {})
            return
        if method == "session/update":
            self._forward_update(message.get("params") or {})

    def _forward_update(self, params):
        update = params.get("update") or {}
        if update.get("sessionUpdate") != "agent_message_chunk":
            return
        content = update.get("content") or {}
        if content.get("type") != "text":
            return
        with self._lock:
            collectors = [chunks for _, chunks in self._pending.values() if chunks is not None]
        for chunks in collectors:
            chunks.append(content["text"])
        if self.on_update is not None:
            self.on_update(content["text"])

    def _answer(self, message):
        try:
            result = self._handle_inbound(message["method"], message.get("params") or {})
        except _RpcError as e:
            self._write({"jsonrpc": "2.0", "id": message["id"], "error": {"code": e.code, "message": e.message}})
            return
        except OSError as e:
            self._write({"jsonrpc": "2.0", "id": message["id"],
                         "error": {"code": INTERNAL_ERROR, "message": str(e)}})
            return
        self._write({"jsonrpc": "2.0", "id": message["id"], "result": result})

    def _handle_inbound(self, method, params):
        if method == "session/request_permission":
            return self._answer_permission(params)
        if method == "fs/read_text_file":
            lines = Path(params["path"]).read_text(encoding="utf-8").splitlines()
            start = (params.get("line") or 1) - 1
            limit = params.get("limit")
            return {"content": "\n".join(lines[start:] if limit is None else lines[start:start + limit])}
        if method == "fs/write_text_file":
            target = Path(params["path"]).resolve()
            # Prefix compare, not commonpath: commonpath raises on a path on another drive.
            if not os.path.normcase(str(target)).startswith(
                    os.path.normcase(str(Path(self.root).resolve())) + os.sep):
                raise _RpcError(METHOD_NOT_FOUND, f"write outside root refused: {target}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(params["content"], encoding="utf-8")
            return {}
        raise _RpcError(METHOD_NOT_FOUND, f"unsupported client method: {method}")

    def _answer_permission(self, params):
        options = params.get("options") or []
        chosen = next((o for o in options if o.get("kind") == "reject_once"), None)
        if chosen is not None:
            return {"outcome": {"outcome": "cancelled"}}
        chosen = next((o for o in options if o.get("kind") == "allow_once"), None)
        if chosen is None:
            chosen = next((o for o in options if o.get("kind") == "allow_always"), None)
        if chosen is None:
            return {"outcome": {"outcome": "cancelled"}}
        return {"outcome": {"outcome": "selected", "optionId": chosen["optionId"]}}

    def _fail_pending(self, reason):
        with self._lock:
            pending, self._pending = self._pending, {}
        for future, _ in pending.values():
            if not future.done():
                future.set_exception(_RpcError(INTERNAL_ERROR, reason))