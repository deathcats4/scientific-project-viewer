//! Project side: list a folder, read text files, and drive the Python scanner.
//!
//! Reading is confined to the chosen root. The scanner is the repository's own
//! `scripts/scan_project.py`, invoked through an interpreter found on the machine;
//! nothing is written into the project folder.
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::Command;

use serde::Serialize;

const TEXT_SUFFIXES: &[&str] = &["md", "txt", "tex", "json", "yaml", "yml", "csv", "py"];
const SKIP_DIRS: &[&str] = &[".git", "__pycache__", "node_modules", ".venv"];
const MAX_TEXT: usize = 200_000;

#[derive(Serialize)]
pub struct Entry {
    name: String,
    path: String,
    dir: bool,
    size: Option<u64>,
    suffix: String,
}

#[derive(Serialize)]
pub struct Review {
    path: String,
    html: String,
}

/// A text file opened in the middle pane. `truncated` means only the first
/// `MAX_TEXT` bytes are shown; the page says so rather than showing a silent cut.
#[derive(Serialize)]
pub struct Text {
    name: String,
    content: String,
    truncated: bool,
    size: u64,
}

/// Windows canonical paths carry a `\\?\` prefix; show paths the way people write them.
pub fn display(path: &Path) -> String {
    let s = path.display().to_string();
    if let Some(rest) = s.strip_prefix(r"\\?\UNC\") {
        return format!(r"\\{rest}");
    }
    if let Some(rest) = s.strip_prefix(r"\\?\") {
        return rest.to_string();
    }
    s
}

fn entry(path: &Path) -> std::io::Result<Entry> {
    let meta = path.metadata()?;
    Ok(Entry {
        name: path
            .file_name()
            .map(|n| n.to_string_lossy().into_owned())
            .unwrap_or_default(),
        path: display(path),
        dir: meta.is_dir(),
        size: meta.is_file().then_some(meta.len()),
        suffix: path
            .extension()
            .map(|e| format!(".{}", e.to_string_lossy().to_ascii_lowercase()))
            .unwrap_or_default(),
    })
}

pub fn list(root: &Path) -> Result<Vec<Entry>, String> {
    let mut entries: Vec<Entry> = std::fs::read_dir(root)
        .map_err(|e| format!("无法读取 {}: {e}", root.display()))?
        .filter_map(|item| item.ok())
        .filter(|item| {
            !SKIP_DIRS
                .iter()
                .any(|skip| item.file_name().to_string_lossy() == *skip)
        })
        .filter_map(|item| entry(&item.path()).ok())
        .collect();
    entries.sort_by(|a, b| b.dir.cmp(&a.dir).then_with(|| a.name.to_lowercase().cmp(&b.name.to_lowercase())));
    Ok(entries)
}

/// The one place a path from the page becomes a path on disk: canonicalised, then
/// checked against the root. Everything else takes the result of this, so no other
/// function has to repeat the check.
fn resolve(root: &Path, path: &str) -> Result<PathBuf, String> {
    let target = PathBuf::from(path)
        .canonicalize()
        .map_err(|e| format!("{path}: {e}"))?;
    if !target.starts_with(root) {
        return Err(format!("{path} 不在所选项目目录内"));
    }
    Ok(target)
}

pub fn list_child(root: &Path, path: &str) -> Result<Vec<Entry>, String> {
    list(&resolve(root, path)?)
}

/// What to do with a document: open it in its own program, or show a PDF in the
/// built-in reader (WebView2 draws PDFs itself, so no outside program is needed).
pub enum Launch {
    System(PathBuf),
    InApp(PathBuf),
}

/// FNV-1a over the canonical path, so two files with the same name in different
/// folders get different staged copies instead of overwriting each other.
fn path_hash(path: &Path) -> u64 {
    let mut hash: u64 = 0xcbf2_9ce4_8422_2325;
    for byte in path.to_string_lossy().as_bytes() {
        hash ^= *byte as u64;
        hash = hash.wrapping_mul(0x0000_0100_0000_01b3);
    }
    hash
}

fn staging_dir() -> PathBuf {
    std::env::temp_dir().join("paper-project-viewer").join("open")
}

/// Copies a document into the app's own temp folder and returns that copy's path.
/// The page needs a URL it may load, which a project path outside the app's origin
/// is not; the copy is read from the project and never written back, and it is
/// replaced on every open so an edited file is never shown stale.
pub fn stage_copy(root: &Path, path: &str) -> Result<String, String> {
    let source = resolve(root, path)?;
    let dir = staging_dir();
    std::fs::create_dir_all(&dir).map_err(|e| format!("无法创建临时目录: {e}"))?;
    let name = source
        .file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_else(|| "document".into());
    let target = dir.join(format!("{:016x}-{name}", path_hash(&source)));
    std::fs::copy(&source, &target).map_err(|e| format!("无法读取 {}: {e}", source.display()))?;
    Ok(display(&target))
}

/// Drops staged copies left from an earlier run; the folder holds only files this
/// app created, and every open copies its document again.
pub fn clean_staging() {
    let dir = staging_dir();
    if let Ok(items) = std::fs::read_dir(&dir) {
        for item in items.flatten() {
            let _ = std::fs::remove_file(item.path());
        }
    }
}

pub fn document_to_open(root: &Path, path: &str) -> Result<Launch, String> {
    let target = resolve(root, path)?;
    if target.is_dir() {
        return Err("这是一个文件夹".into());
    }
    let suffix = target
        .extension()
        .map(|e| e.to_string_lossy().to_ascii_lowercase())
        .unwrap_or_default();
    Ok(if suffix == "pdf" { Launch::InApp(target) } else { Launch::System(target) })
}

pub fn read_text(root: &Path, path: &str) -> Result<Text, String> {
    let target = resolve(root, path)?;
    let suffix = target
        .extension()
        .map(|e| e.to_string_lossy().to_ascii_lowercase())
        .unwrap_or_default();
    if !TEXT_SUFFIXES.contains(&suffix.as_str()) {
        return Err(format!("{path} 不能按文本预览"));
    }
    let size = std::fs::metadata(&target).map_err(|e| format!("{path}: {e}"))?.len();
    // Read at most MAX_TEXT bytes: a large log must not be loaded whole to preview.
    let mut bytes = Vec::with_capacity(size.min(MAX_TEXT as u64) as usize);
    std::fs::File::open(&target)
        .map_err(|e| format!("{path}: {e}"))?
        .take(MAX_TEXT as u64)
        .read_to_end(&mut bytes)
        .map_err(|e| format!("{path}: {e}"))?;
    Ok(Text {
        name: target
            .file_name()
            .map(|n| n.to_string_lossy().into_owned())
            .unwrap_or_default(),
        content: String::from_utf8_lossy(&bytes).into_owned(),
        truncated: size > MAX_TEXT as u64,
        size,
    })
}

/// Find a Python: `PPV_PYTHON`, then `python`/`py` on PATH.
fn python() -> Result<String, String> {
    if let Ok(explicit) = std::env::var("PPV_PYTHON") {
        return Ok(explicit);
    }
    for name in ["python", "python3", "py"] {
        if which(name).is_some() {
            return Ok(name.to_string());
        }
    }
    Err("找不到 Python 3.10+：请安装 Python，或设 PPV_PYTHON 指向解释器".to_string())
}

fn which(name: &str) -> Option<PathBuf> {
    let exts = if cfg!(windows) {
        vec!["exe", "cmd", "bat"]
    } else {
        vec![""]
    };
    let path = std::env::var_os("PATH")?;
    std::env::split_paths(&path).find_map(|dir| {
        exts.iter().map(|ext| {
            if ext.is_empty() {
                dir.join(name)
            } else {
                dir.join(format!("{name}.{ext}"))
            }
        })
        .find(|candidate| candidate.is_file())
    })
}

fn scanner() -> Result<PathBuf, String> {
    // The scanner lives beside the binary in a bundle, or a few levels up in a checkout.
    if let Ok(explicit) = std::env::var("PPV_SCANNER") {
        return Ok(PathBuf::from(explicit));
    }
    let mut candidates = Vec::new();
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            candidates.push(dir.join("scripts").join("scan_project.py"));
            candidates.push(dir.join("..").join("..").join("scripts").join("scan_project.py"));
            candidates.push(dir.join("..").join("..").join("..").join("scripts").join("scan_project.py"));
        }
    }
    candidates.push(PathBuf::from("scripts").join("scan_project.py"));
    candidates
        .into_iter()
        .find(|p| p.is_file())
        .ok_or_else(|| "找不到 scripts/scan_project.py：请从仓库根目录运行，或把 scripts/ 放到程序旁边".to_string())
}

pub fn render(root: &Path) -> Result<Review, String> {
    let scan = scanner()?;
    let out = std::env::temp_dir()
        .join("paper-project-viewer")
        .join(format!("{}.html", root.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| "project".into())));
    std::fs::create_dir_all(out.parent().expect("temp dir has a parent"))
        .map_err(|e| format!("无法创建临时目录: {e}"))?;

    let output = Command::new(python()?)
        .arg("-B")
        .arg("-X")
        .arg("utf8")
        .arg(&scan)
        .arg("--root")
        .arg(root)
        .arg("--out")
        .arg(&out)
        .output()
        .map_err(|e| format!("无法运行扫描器: {e}"))?;
    if !output.status.success() {
        return Err(format!(
            "扫描失败（{}）：{}",
            output.status,
            String::from_utf8_lossy(&output.stderr).trim()
        ));
    }
    let html = std::fs::read_to_string(&out).map_err(|e| format!("读取页面失败: {e}"))?;
    Ok(Review { path: out.display().to_string(), html })
}