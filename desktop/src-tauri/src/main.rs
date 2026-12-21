//! Tauri shell for the review workbench.
//!
//! The scanner stays where it is (Python, in `scripts/`); this binary only picks a
//! folder, streams the generated review page, and talks to a local agent over ACP.
//! Nothing here writes into the project folder.
//!
//! Operation gating: the window may hold one operation at a time. `take` is the
//! only way to claim that slot and it refuses while another is held, so a double
//! click or a pending prompt cannot start a second scan or a second agent turn.
//! `cancel_op` releases the slot and marks the work as abandoned, so a result that
//! still arrives afterwards is discarded instead of landing on a newer page.
mod acp;
mod project;

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::sync::Mutex;

use serde::Serialize;
use tauri::{Manager, State};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_opener::OpenerExt;

struct AppState {
    root: Mutex<Option<PathBuf>>,
    /// Operation the window currently holds, if any.
    current: Mutex<Option<String>>,
    /// Set when the held operation is cancelled; its late result must be dropped.
    aborted: Arc<AtomicBool>,
    agent: acp::Agent,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Loaded {
    root: String,
    name: String,
    children: Vec<project::Entry>,
}

impl Loaded {
    fn of(root: PathBuf, children: Vec<project::Entry>) -> Self {
        Loaded {
            name: root
                .file_name()
                .map(|n| n.to_string_lossy().into_owned())
                .unwrap_or_else(|| project::display(&root)),
            root: project::display(&root),
            children,
        }
    }
}

fn require_root(state: &State<'_, AppState>) -> Result<PathBuf, String> {
    state
        .root
        .lock()
        .expect("root lock")
        .clone()
        .ok_or_else(|| "还没有选择项目文件夹".to_string())
}

fn release(state: &AppState, op: &str) {
    let mut current = state.current.lock().expect("current lock");
    if current.as_deref() == Some(op) {
        *current = None;
    }
    state.aborted.store(false, Ordering::SeqCst);
}

/// Claims the slot for `op`. `preempt` lets this command replace an earlier run of
/// the same operation, which is then marked abandoned, so only the newest result is
/// ever shown.
fn take(state: &AppState, op: &str, preempt: bool) -> bool {
    let mut current = state.current.lock().expect("current lock");
    match current.as_deref() {
        None => {}
        Some(held) if preempt && held == op => {
            state.aborted.store(true, Ordering::SeqCst);
        }
        Some(_) => return false,
    }
    state.aborted.store(false, Ordering::SeqCst);
    *current = Some(op.to_string());
    true
}

#[tauri::command]
fn cancel_op(state: State<'_, AppState>) {
    state.aborted.store(true, Ordering::SeqCst);
    *state.current.lock().expect("current lock") = None;
    state.agent.cancel();
}

#[tauri::command]
fn initial_folder(state: State<'_, AppState>) -> Option<Loaded> {
    let root = state.root.lock().expect("root lock").clone()?;
    let children = project::list(&root).ok()?;
    Some(Loaded::of(root, children))
}

#[tauri::command]
fn load_folder(path: String, state: State<'_, AppState>) -> Result<Loaded, String> {
    let root = PathBuf::from(&path)
        .canonicalize()
        .map_err(|e| format!("无法打开 {path}: {e}"))?;
    if !root.is_dir() {
        return Err(format!("{path} 不是文件夹"));
    }
    let children = project::list(&root)?;
    state.agent.set_root(root.clone());
    *state.root.lock().expect("root lock") = Some(root.clone());
    Ok(Loaded::of(root, children))
}

#[tauri::command]
fn list_dir(path: String, state: State<'_, AppState>) -> Result<Vec<project::Entry>, String> {
    let root = require_root(&state)?;
    project::list_child(&root, &path)
}

#[tauri::command]
fn read_text(path: String, state: State<'_, AppState>) -> Result<project::Text, String> {
    let root = require_root(&state)?;
    project::read_text(&root, &path)
}

/// Stages a copy of an image in the app's temp folder and returns its path, which
/// the page loads through the asset protocol. The project file is only read.
#[tauri::command]
fn staged_copy(path: String, state: State<'_, AppState>) -> Result<String, String> {
    let root = require_root(&state)?;
    project::stage_copy(&root, &path)
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Opened {
    name: String,
    /// Set when the document is shown inside the app (a staged copy of a PDF).
    view: Option<String>,
}

/// Opens a document: Word, sheets and slides go to their own program through the
/// Shell; a PDF is staged and returned for the built-in reader, which works even on
/// a machine with nothing registered for PDFs.
#[tauri::command]
fn open_document(app: tauri::AppHandle, path: String, state: State<'_, AppState>) -> Result<Opened, String> {
    let root = require_root(&state)?;
    let (name, launched) = match project::document_to_open(&root, &path)? {
        project::Launch::System(target) => (
            target.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default(),
            target,
        ),
        project::Launch::InApp(target) => {
            let copy = project::stage_copy(&root, &path)?;
            return Ok(Opened {
                name: target.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default(),
                view: Some(copy),
            });
        }
    };
    // A machine with nothing registered for this extension gets a plain message
    // rather than a success that opened nothing.
    app.opener()
        .open_path(launched.to_string_lossy().into_owned(), None::<&str>)
        .map_err(|_| format!("这台机器没有登记 .{} 的打开方式，可在资源管理器里右键“打开方式”指定一个",
            launched.extension().map(|e| e.to_string_lossy().into_owned()).unwrap_or_default()))?;
    Ok(Opened { name, view: None })
}

/// Scans the project and returns the review page. Held as the `scan` operation;
/// `preempt` replaces an earlier scan so a second click re-runs instead of waiting.
#[tauri::command]
async fn build_review(preempt: bool, state: State<'_, AppState>) -> Result<project::Review, String> {
    if !take(&state, "scan", preempt) {
        return Err("正在扫描，请等这一次结束".into());
    }
    let Ok(root) = require_root(&state) else {
        release(&state, "scan");
        return Err("还没有选择项目文件夹".into());
    };
    let aborted = state.aborted.clone();
    let result = tauri::async_runtime::spawn_blocking(move || project::render(&root))
        .await
        .map_err(|e| e.to_string())
        .and_then(|inner| inner);
    release(&state, "scan");
    if aborted.load(Ordering::SeqCst) {
        return Err("已取消".into());
    }
    result
}

/// Async on purpose: a sync command runs on the main thread, where the blocking
/// dialog waits on the same message loop that would have to service the webview.
#[tauri::command]
async fn pick_folder(app: tauri::AppHandle) -> Option<String> {
    app.dialog()
        .file()
        .set_title("选择要审阅的论文文件夹（只读）")
        .blocking_pick_folder()
        .and_then(|p| p.into_path().ok())
        .map(|p| p.display().to_string())
}

#[tauri::command]
fn agents(state: State<'_, AppState>) -> acp::Status {
    state.agent.status()
}

#[tauri::command]
fn select_agent(name: String, state: State<'_, AppState>) -> acp::Status {
    state.agent.select(&name);
    state.agent.status()
}

/// One prompt turn with the local agent. Held as the `ask` operation: a second
/// send while one is running is refused, and `cancel_op` stops the running turn.
#[tauri::command]
async fn ask(text: String, state: State<'_, AppState>) -> Result<acp::Reply, String> {
    let trimmed = text.trim();
    if trimmed.is_empty() {
        return Err("内容为空".into());
    }
    if !take(&state, "ask", false) {
        return Err("agent 还在回上一条，先取消或等它说完".into());
    }
    let agent = state.agent.clone();
    let aborted = state.aborted.clone();
    let text = trimmed.to_string();
    let joined = tauri::async_runtime::spawn_blocking(move || agent.send(&text)).await;
    release(&state, "ask");
    if aborted.load(Ordering::SeqCst) {
        return Err("已取消".into());
    }
    Ok(joined.map_err(|e| e.to_string())?)
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .manage(AppState {
            root: Mutex::new(None),
            current: Mutex::new(None),
            aborted: Arc::new(AtomicBool::new(false)),
            agent: acp::Agent::default(),
        })
        .invoke_handler(tauri::generate_handler![
            cancel_op,
            initial_folder,
            load_folder,
            list_dir,
            read_text,
            staged_copy,
            open_document,
            build_review,
            pick_folder,
            agents,
            select_agent,
            ask
        ])
        .setup(|app| {
            project::clean_staging();
            // The config asks for a maximized window, but Windows sometimes hands it
            // over minimized when launched from a shortcut; asking again is harmless.
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.maximize();
            }
            if let Some(arg) = std::env::args().nth(1) {
                // A folder passed on the command line wins; anything that isn't one is
                // a webview/Chromium switch and must not stop the window from showing.
                let root = PathBuf::from(&arg).canonicalize().unwrap_or_else(|_| PathBuf::from(&arg));
                if root.is_dir() {
                    let state = app.state::<AppState>();
                    state.agent.set_root(root.clone());
                    *state.root.lock().expect("root lock") = Some(root);
                }
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running the viewer");
}
