//! Agent Client Protocol client: one local agent subprocess, JSON-RPC over stdio.
//!
//! Protocol version 1 (v2 is still preview and drops the client filesystem
//! methods). Each message is one UTF-8 JSON object per line. A reader thread owns
//! stdout and pushes parsed messages into a channel; requests wait on that channel,
//! answering the agent's inbound requests as they arrive.
//!
//! Permission requests are allowed once for read/search/edit tool calls whose
//! paths stay inside the project root; everything else is refused through the
//! agent's reject option (or cancelled). `fs/write_text_file` is only honoured
//! inside the root.
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{channel, Receiver};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

const PROTOCOL_VERSION: u64 = 1;
const INIT_TIMEOUT: Duration = Duration::from_secs(120);
const PROMPT_TIMEOUT: Duration = Duration::from_secs(600);

pub struct Preset {
    name: &'static str,
    /// Command line. The Claude adapter was renamed from `claude-code-acp` to
    /// `claude-agent-acp`; Codex's is published by the ACP org.
    argv: &'static [&'static str],
    /// Binaries that must exist on PATH: the command itself, plus whatever an
    /// adapter spawns underneath (the Claude adapter runs the local `claude` CLI).
    needs: &'static [&'static str],
    /// One line shown next to the agent name in the picker.
    note: &'static str,
}

/// `baocode` is not a separate ACP server: BaoCode's own agent sits on Claude
/// Code, so it runs the same adapter and `claude` CLI as `claude-code`.
pub const PRESETS: &[Preset] = &[
    Preset {
        name: "claude-code",
        argv: &["npx", "-y", "@zed-industries/claude-agent-acp"],
        needs: &["npx", "claude"],
        note: "Claude Code ACP 适配器",
    },
    Preset {
        name: "baocode",
        argv: &["npx", "-y", "@zed-industries/claude-agent-acp"],
        needs: &["npx", "claude"],
        note: "同 claude-code，底层走 Claude Code",
    },
    Preset {
        name: "opencode",
        argv: &["opencode", "acp"],
        needs: &["opencode"],
        note: "opencode 自带 ACP",
    },
    Preset {
        name: "codex",
        argv: &["npx", "-y", "@agentclientprotocol/codex-acp"],
        needs: &["npx"],
        note: "Codex ACP 适配器",
    },
    Preset {
        name: "gemini",
        argv: &["gemini", "--acp"],
        needs: &["gemini"],
        note: "Gemini CLI 自带",
    },
];

fn missing_for(preset: &Preset) -> Vec<&'static str> {
    preset.needs.iter().copied().filter(|bin| which(bin).is_none()).collect()
}

fn install_hint(bin: &str) -> &'static str {
    match bin {
        "npx" => "先装 Node.js",
        "claude" => "先装 Claude Code CLI 并登录",
        "opencode" => "先装 opencode CLI",
        "gemini" => "先装 Gemini CLI",
        _ => "先装对应 CLI",
    }
}

#[derive(Serialize)]
pub struct AgentInfo {
    name: &'static str,
    command: String,
    available: bool,
    note: &'static str,
    missing: Vec<&'static str>,
}

#[derive(Serialize)]
pub struct Status {
    agents: Vec<AgentInfo>,
    selected: String,
    session: bool,
}

#[derive(Serialize)]
pub struct Reply {
    ok: bool,
    text: String,
    error: Option<String>,
    /// Tool calls the agent made during this turn, in order, as short labels. They
    /// tell the reader what the agent touched without opening its own transcript.
    tools: Vec<String>,
}

#[derive(Deserialize)]
struct Incoming {
    #[serde(default)]
    id: Option<Value>,
    #[serde(default)]
    method: Option<String>,
    #[serde(default)]
    params: Value,
    #[serde(default)]
    result: Option<Value>,
    #[serde(default)]
    error: Option<Value>,
}

struct Running {
    child: Child,
    stdin: ChildStdin,
    session: Option<String>,
    inbox: Receiver<Incoming>,
}

impl Running {
    fn send(&mut self, message: Value) {
        if let Ok(line) = serde_json::to_string(&message) {
            let _ = writeln!(self.stdin, "{line}");
            let _ = self.stdin.flush();
        }
    }
}

pub struct Agent {
    root: Arc<Mutex<Option<PathBuf>>>,
    selected: Arc<Mutex<String>>,
    running: Arc<Mutex<Option<Running>>>,
}

impl Default for Agent {
    fn default() -> Self {
        Agent {
            root: Arc::new(Mutex::new(None)),
            selected: Arc::new(Mutex::new(PRESETS[0].name.to_string())),
            running: Arc::new(Mutex::new(None)),
        }
    }
}

impl Clone for Agent {
    fn clone(&self) -> Self {
        Agent {
            root: Arc::clone(&self.root),
            selected: Arc::clone(&self.selected),
            running: Arc::clone(&self.running),
        }
    }
}

impl Agent {
    pub fn set_root(&self, root: PathBuf) {
        let changed = self.root.lock().expect("root lock").as_ref() != Some(&root);
        *self.root.lock().expect("root lock") = Some(root);
        if changed {
            self.stop();
        }
    }

    pub fn select(&self, name: &str) {
        if !PRESETS.iter().any(|preset| preset.name == name) {
            return;
        }
        *self.selected.lock().expect("selected lock") = name.to_string();
        self.stop();
    }

    pub fn status(&self) -> Status {
        let running = self.running.lock().expect("agent lock");
        Status {
            agents: PRESETS
                .iter()
                .map(|preset| {
                    let missing = missing_for(preset);
                    AgentInfo {
                        name: preset.name,
                        command: preset.argv.join(" "),
                        available: missing.is_empty(),
                        note: preset.note,
                        missing,
                    }
                })
                .collect(),
            selected: self.selected.lock().expect("selected lock").clone(),
            session: running.as_ref().is_some_and(|r| r.session.is_some()),
        }
    }

    /// Ask the running turn to stop but keep the subprocess and session for the
    /// next message; a turn that is not running makes this a no-op.
    pub fn cancel(&self) {
        let mut slot = self.running.lock().expect("agent lock");
        if let Some(running) = slot.as_mut() {
            if let Some(session) = running.session.clone() {
                running.send(json!({
                    "jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": session}
                }));
            }
        }
    }

    pub fn stop(&self) {
        let mut slot = self.running.lock().expect("agent lock");
        if let Some(mut running) = slot.take() {
            if cfg!(windows) {
                let _ = Command::new("taskkill")
                    .args(["/PID", &running.child.id().to_string(), "/T", "/F"])
                    .output();
            }
            let _ = running.child.kill();
            let _ = running.child.wait();
        }
    }

    pub fn send(&self, text: &str) -> Reply {
        if let Err(message) = self.ensure_session() {
            return Reply { ok: false, text: String::new(), error: Some(message), tools: Vec::new() };
        }
        let mut slot = self.running.lock().expect("agent lock");
        let Some(running) = slot.as_mut() else {
            return Reply {
                ok: false,
                text: String::new(),
                error: Some("agent 进程已退出".into()),
                tools: Vec::new(),
            };
        };
        let session = running.session.clone().expect("session started");
        running.send(json!({
            "jsonrpc": "2.0", "id": "prompt", "method": "session/prompt",
            "params": {"sessionId": session, "prompt": [{"type": "text", "text": text}]}
        }));
        let deadline = Instant::now() + PROMPT_TIMEOUT;
        let mut collected = String::new();
        let mut tools = Vec::new();
        loop {
            if Instant::now() > deadline {
                running.send(json!({
                    "jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": session}
                }));
                return Reply { ok: false, text: collected, error: Some("timeout".into()), tools };
            }
            let Ok(message) = running.inbox.recv_timeout(Duration::from_millis(200)) else {
                continue;
            };
            if message.id.as_ref().and_then(Value::as_str) == Some("prompt") {
                return match (message.result, message.error) {
                    (Some(_), _) => Reply { ok: true, text: collected, error: None, tools },
                    (_, Some(err)) => Reply {
                        ok: false,
                        text: collected,
                        error: Some(err["message"].as_str().unwrap_or("agent 返回错误").to_string()),
                        tools,
                    },
                    _ => Reply { ok: false, text: collected, error: Some("空应答".into()), tools },
                };
            }
            let update = &message.params["update"];
            match update["sessionUpdate"].as_str() {
                // Only the assistant's visible reply belongs in the bubble; the
                // `agent_thought_chunk` updates are its private reasoning.
                Some("agent_message_chunk") => {
                    if let Some(chunk) = update["content"]["text"].as_str() {
                        collected.push_str(chunk);
                    }
                }
                // A tool call is announced once, then followed by `tool_call_update`
                // notifications; only the first carries the title we want to list.
                Some("tool_call") => {
                    let kind = update["kind"].as_str().unwrap_or("tool");
                    let title = update["title"].as_str().unwrap_or("");
                    tools.push(if title.is_empty() { kind.to_string() } else { format!("{kind}: {title}") });
                }
                _ => {}
            }
            answer(&self.root, running, message);
        }
    }

    fn ensure_session(&self) -> Result<(), String> {
        if self.running.lock().expect("agent lock").as_ref().is_some_and(|r| r.session.is_some()) {
            return Ok(());
        }
        self.stop();

        let name = self.selected.lock().expect("selected lock").clone();
        let preset = PRESETS
            .iter()
            .find(|preset| preset.name == name.as_str())
            .ok_or_else(|| format!("未知 agent: {name}"))?;
        let missing = missing_for(preset);
        if !missing.is_empty() {
            let detail: Vec<String> = missing.iter().map(|bin| format!("{bin}（{}）", install_hint(bin))).collect();
            return Err(format!("缺少 {}：先装好再试", detail.join("、")));
        }
        let argv = preset.argv;
        let binary = which(argv[0]).ok_or_else(|| format!("找不到 {}：{}", argv[0], install_hint(argv[0])))?;
        let root = self
            .root
            .lock()
            .expect("root lock")
            .clone()
            .ok_or_else(|| "还没有选择项目文件夹".to_string())?;

        let mut child = Command::new(&binary)
            .args(&argv[1..])
            .current_dir(&root)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|e| format!("无法启动 {}: {e}", binary.display()))?;
        let stdin = child.stdin.take().ok_or("agent 没有 stdin")?;
        let stdout = child.stdout.take().ok_or("agent 没有 stdout")?;
        let (tx, inbox) = channel();
        std::thread::spawn(move || {
            for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                if let Ok(message) = serde_json::from_str::<Incoming>(&line) {
                    if tx.send(message).is_err() {
                        return;
                    }
                }
            }
        });

        let mut running = Running { child, stdin, session: None, inbox };
        running.send(json!({
            "jsonrpc": "2.0", "id": "init", "method": "initialize",
            "params": {
                "protocolVersion": PROTOCOL_VERSION,
                "clientCapabilities": {"fs": {"readTextFile": true, "writeTextFile": true}},
                "clientInfo": {"name": "paper-project-viewer", "version": env!("CARGO_PKG_VERSION")}
            }
        }));
        let started = wait(&self.root, &mut running, "init", INIT_TIMEOUT).and_then(|value| {
            let version = value["protocolVersion"].as_u64();
            match version {
                Some(v) if v == PROTOCOL_VERSION => Ok(()),
                other => Err(format!("agent 协议版本不匹配: {other:?}")),
            }
        });
        let created = started.and_then(|_| {
            running.send(json!({
                "jsonrpc": "2.0", "id": "new", "method": "session/new",
                "params": {"cwd": crate::project::display(&root), "mcpServers": []}
            }));
            wait(&self.root, &mut running, "new", INIT_TIMEOUT)
                .and_then(|value| value["sessionId"].as_str().map(str::to_string).ok_or_else(|| "agent 没有返回 sessionId".to_string()))
        });
        match created {
            Ok(session) => {
                running.session = Some(session);
                *self.running.lock().expect("agent lock") = Some(running);
                Ok(())
            }
            Err(message) => {
                let _ = running.child.kill();
                Err(message)
            }
        }
    }
}

fn wait(root: &Arc<Mutex<Option<PathBuf>>>, running: &mut Running, id: &str, timeout: Duration) -> Result<Value, String> {
    let deadline = Instant::now() + timeout;
    loop {
        if Instant::now() > deadline {
            return Err(format!("agent 没有在 {}s 内应答 {id}", timeout.as_secs()));
        }
        let Ok(message) = running.inbox.recv_timeout(Duration::from_millis(200)) else {
            continue;
        };
        if message.id.as_ref().and_then(Value::as_str) == Some(id) {
            return match (message.result, message.error) {
                (Some(value), _) => Ok(value),
                (_, Some(err)) => Err(err["message"].as_str().unwrap_or("agent 返回错误").to_string()),
                _ => Err("agent 的应答既无 result 也无 error".to_string()),
            };
        }
        answer(root, running, message);
    }
}

fn answer(root: &Arc<Mutex<Option<PathBuf>>>, running: &mut Running, message: Incoming) {
    let (Some(id), Some(method)) = (message.id, message.method) else {
        return;
    };
    let result = match method.as_str() {
        "session/request_permission" => Ok(permission(root, &message.params)),
        "fs/read_text_file" => read_file(root, &message.params),
        "fs/write_text_file" => write_file(root, &message.params),
        other => Err((-32601, format!("未实现: {other}"))),
    };
    let reply = match result {
        Ok(value) => json!({"jsonrpc": "2.0", "id": id, "result": value}),
        Err((code, text)) => json!({"jsonrpc": "2.0", "id": id, "error": {"code": code, "message": text}}),
    };
    running.send(reply);
}

/// Tool kinds that only read the project, plus edits whose target stays inside it,
/// are allowed once. Anything else (shell, deletes, moves, paths outside the root)
/// goes back to the agent as a rejection.
fn permission(root: &Arc<Mutex<Option<PathBuf>>>, params: &Value) -> Value {
    let options = params["options"].as_array().cloned().unwrap_or_default();
    let tool = &params["toolCall"];
    let kind = tool["kind"].as_str().unwrap_or_default();
    let input = &tool["rawInput"];
    let path = ["file_path", "path", "filePath"]
        .iter()
        .find_map(|key| input[*key].as_str())
        .map(PathBuf::from);
    let inside = match kind {
        "read" | "search" => path.as_ref().is_none_or(|path| resolve_inside(root, path).is_some()),
        "edit" => path.as_ref().is_some_and(|path| resolve_inside(root, path).is_some()),
        _ => false,
    };
    let pick = |kind: &str| {
        options
            .iter()
            .find(|o| o["kind"] == kind)
            .map(|o| json!({"outcome": {"outcome": "selected", "optionId": o["optionId"]}}))
    };
    if inside {
        if let Some(selected) = pick("allow_once") {
            return selected;
        }
    }
    pick("reject_once").unwrap_or_else(|| json!({"outcome": {"outcome": "cancelled"}}))
}

/// Resolves `path` (relative paths are taken from the project root) and returns the
/// real path only when it stays inside the root. A file that does not exist yet
/// resolves through its canonical parent, so new files inside the project are accepted.
fn resolve_inside(root: &Arc<Mutex<Option<PathBuf>>>, path: &PathBuf) -> Option<PathBuf> {
    let root = root.lock().expect("root lock").clone()?;
    let root = root.canonicalize().ok()?;
    let absolute = if path.is_absolute() { path.clone() } else { root.join(path) };
    let target = absolute.canonicalize().ok().or_else(|| {
        let parent = absolute.parent()?.canonicalize().ok()?;
        Some(parent.join(absolute.file_name()?))
    })?;
    target.starts_with(&root).then_some(target)
}

fn read_file(root: &Arc<Mutex<Option<PathBuf>>>, params: &Value) -> Result<Value, (i32, String)> {
    let requested = PathBuf::from(params["path"].as_str().unwrap_or_default());
    let Some(target) = resolve_inside(root, &requested) else {
        return Err((-32002, format!("拒绝读取项目之外的路径: {}", requested.display())));
    };
    let content = std::fs::read_to_string(&target).map_err(|e| (-32002, e.to_string()))?;
    let start = params["line"].as_u64().map(|n| (n.saturating_sub(1)) as usize);
    let content = match start {
        None => content,
        Some(start) => {
            let lines: Vec<&str> = content.lines().skip(start).collect();
            match params["limit"].as_u64() {
                Some(limit) => lines[..lines.len().min(limit as usize)].join("\n"),
                None => lines.join("\n"),
            }
        }
    };
    Ok(json!({"content": content}))
}

fn write_file(root: &Arc<Mutex<Option<PathBuf>>>, params: &Value) -> Result<Value, (i32, String)> {
    let requested = PathBuf::from(params["path"].as_str().unwrap_or_default());
    let Some(target) = resolve_inside(root, &requested) else {
        return Err((-32002, format!("拒绝写入项目之外的路径: {}", requested.display())));
    };
    if let Some(parent) = target.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    std::fs::write(&target, params["content"].as_str().unwrap_or_default())
        .map(|_| json!({}))
        .map_err(|e| (-32603, e.to_string()))
}

fn which(name: &str) -> Option<PathBuf> {
    let exts: &[&str] = if cfg!(windows) { &["exe", "cmd", "bat"] } else { &[""] };
    let path = std::env::var_os("PATH")?;
    std::env::split_paths(&path).find_map(|dir| {
        exts.iter()
            .map(|ext| if ext.is_empty() { dir.join(name) } else { dir.join(format!("{name}.{ext}")) })
            .find(|candidate| candidate.is_file())
    })
}