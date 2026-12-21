# -*- coding: utf-8 -*-
"""用假 agent 验协议层：不依赖任何真实凭据，也不需要 npx。

假 agent 是一个小 Python 脚本，按 ACP v1 应答 initialize / session/new /
session/prompt，并在一次提问里发回消息块、一个工具调用、一次权限请求。
"""
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from paper_viewer import acp

FAKE_AGENT = textwrap.dedent('''
    import json, sys

    def send(msg):
        sys.stdout.write(json.dumps(msg) + "\\n")
        sys.stdout.flush()

    for line in sys.stdin:
        msg = json.loads(line)
        method, mid = msg.get("method"), msg.get("id")

        if method == "initialize":
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": 1, "agentCapabilities": {}, "authMethods": []}})
        elif method == "session/new":
            send({"jsonrpc": "2.0", "id": mid, "result": {"sessionId": "s1"}})
        elif method == "session/prompt":
            sid = msg["params"]["sessionId"]
            for chunk in ("好", "的"):
                send({"jsonrpc": "2.0", "method": "session/update", "params": {
                    "sessionId": sid,
                    "update": {"sessionUpdate": "agent_message_chunk",
                               "content": {"type": "text", "text": chunk}}}})
            send({"jsonrpc": "2.0", "id": 900, "method": "session/request_permission",
                  "params": {"sessionId": sid,
                             "toolCall": {"toolCallId": "t1", "title": "写文件"},
                             "options": [
                                 {"optionId": "a1", "name": "允许", "kind": "allow_once"},
                                 {"optionId": "r1", "name": "拒绝", "kind": "reject_once"}]}})
            send({"jsonrpc": "2.0", "id": mid, "result": {"stopReason": "end_turn"}})
        elif mid is not None:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "nope"}})
''')


@pytest.fixture
def fake(tmp_path, monkeypatch):
    script = tmp_path / "fake_agent.py"
    script.write_text(FAKE_AGENT, encoding="utf-8")
    monkeypatch.setitem(acp.PRESETS, "fake", [sys.executable, "-u", str(script)])
    return tmp_path


def test_turn_collects_message_chunks(fake):
    panel = acp.AgentPanel()
    panel.select("fake")
    panel.set_root(str(fake))
    result = panel.send("你好")
    panel.shutdown()
    assert result["ok"] is True, result["error"]
    assert result["text"] == "好的"


def test_permission_prefers_reject(fake):
    panel = acp.AgentPanel()
    options = [{"optionId": "a1", "kind": "allow_once"},
               {"optionId": "r1", "kind": "reject_once"}]
    assert panel._answer_permission({"options": options}) == {
        "outcome": {"outcome": "cancelled"}}


def test_permission_allows_when_no_reject(fake):
    panel = acp.AgentPanel()
    options = [{"optionId": "a1", "kind": "allow_once"}]
    assert panel._answer_permission({"options": options}) == {
        "outcome": {"outcome": "selected", "optionId": "a1"}}


def test_write_outside_root_is_refused(tmp_path):
    panel = acp.AgentPanel()
    panel.set_root(str(tmp_path / "project"))
    (tmp_path / "project").mkdir()
    with pytest.raises(acp._RpcError):
        panel._handle_inbound("fs/write_text_file",
                              {"path": str(tmp_path / "elsewhere.txt"), "content": "x"})


def test_shutdown_is_idempotent(fake):
    panel = acp.AgentPanel()
    panel.select("fake")
    panel.set_root(str(fake))
    panel.send("你好")
    panel.shutdown()
    panel.shutdown()