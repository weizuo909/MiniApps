#![cfg_attr(target_os = "windows", windows_subsystem = "windows")]

use std::env;
use std::ffi::OsString;
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{SystemTime, UNIX_EPOCH};

#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;

#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

struct LaunchContext {
    project_root: PathBuf,
    app_executable: PathBuf,
}

fn main() {
    let mut check_only = false;
    let mut launch_args = Vec::new();
    for arg in env::args_os().skip(1) {
        if arg == "--check" {
            check_only = true;
        } else {
            launch_args.push(arg);
        }
    }

    if let Err(error) = run(check_only, &launch_args) {
        show_error(
            "PromptBook Studio 启动失败",
            &format!("{error}\n\n详细记录见工程 logs/launcher.log。"),
        );
        std::process::exit(1);
    }
}

fn run(check_only: bool, launch_args: &[OsString]) -> Result<(), String> {
    let context = validate_environment()?;
    append_log(
        &context.project_root,
        &format!("正式程序检查通过：{}", context.app_executable.display()),
    )?;

    if check_only {
        return Ok(());
    }

    append_log(&context.project_root, "快速启动已编译 PromptBook Studio")?;
    let log_path = log_path(&context.project_root);
    let stdout = OpenOptions::new()
        .create(true)
        .append(true)
        .open(&log_path)
        .map_err(|error| format!("无法打开启动日志 {}：{error}", log_path.display()))?;
    let stderr = stdout
        .try_clone()
        .map_err(|error| format!("无法复制启动日志句柄：{error}"))?;

    let mut command = Command::new(&context.app_executable);
    command
        .args(launch_args)
        .current_dir(&context.project_root)
        .stdin(Stdio::null())
        .stdout(Stdio::from(stdout))
        .stderr(Stdio::from(stderr));

    #[cfg(target_os = "windows")]
    command.creation_flags(CREATE_NO_WINDOW);

    let child = command.spawn().map_err(|error| {
        format!(
            "无法启动正式程序 {}：{error}",
            context.app_executable.display()
        )
    })?;
    append_log(
        &context.project_root,
        &format!("PromptBook Studio 已启动，进程 ID={}", child.id()),
    )
}

fn validate_environment() -> Result<LaunchContext, String> {
    let project_root = find_project_root()?;
    let app_executable = project_root
        .join("src-tauri")
        .join("target")
        .join("release")
        .join("promptbook-studio.exe");
    if !app_executable.is_file() {
        return Err(format!(
            "正式程序不存在：{}。请运行 launcher\\build.ps1 重新生成程序。",
            app_executable.display()
        ));
    }

    Ok(LaunchContext {
        project_root,
        app_executable,
    })
}

fn find_project_root() -> Result<PathBuf, String> {
    let executable = env::current_exe().map_err(|error| format!("无法定位启动器：{error}"))?;
    let current_dir = env::current_dir().map_err(|error| format!("无法读取当前目录：{error}"))?;

    if let Some(executable_dir) = executable.parent() {
        let nested_project = executable_dir.join("src").join("PromptBook-Studio");
        if is_project_root(&nested_project) {
            return Ok(nested_project);
        }
    }

    let starts = [
        executable.parent().map(Path::to_path_buf),
        Some(current_dir),
    ];

    for start in starts.into_iter().flatten() {
        for candidate in start.ancestors() {
            if is_project_root(candidate) {
                return Ok(candidate.to_path_buf());
            }
        }
    }

    Err(
        "找不到 PromptBook Studio 源码目录；请把启动器放回 PromptBook Studio 工程总目录。"
            .to_string(),
    )
}

fn is_project_root(candidate: &Path) -> bool {
    candidate.join("package.json").is_file()
        && candidate.join("src").is_dir()
        && candidate.join("src-tauri").is_dir()
}

fn log_path(project_root: &Path) -> PathBuf {
    project_root.join("logs").join("launcher.log")
}

fn append_log(project_root: &Path, message: &str) -> Result<(), String> {
    let logs = project_root.join("logs");
    fs::create_dir_all(&logs)
        .map_err(|error| format!("无法创建日志目录 {}：{error}", logs.display()))?;
    let path = log_path(project_root);
    let mut file = OpenOptions::new()
        .create(true)
        .append(true)
        .open(&path)
        .map_err(|error| format!("无法写入启动日志 {}：{error}", path.display()))?;
    let timestamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_secs())
        .unwrap_or_default();
    writeln!(file, "[{timestamp}] {message}")
        .map_err(|error| format!("无法写入启动日志 {}：{error}", path.display()))
}

#[cfg(target_os = "windows")]
fn show_error(title: &str, message: &str) {
    use std::os::windows::ffi::OsStrExt;
    use windows_sys::Win32::UI::WindowsAndMessaging::{MessageBoxW, MB_ICONERROR, MB_OK};

    let title = std::ffi::OsStr::new(title)
        .encode_wide()
        .chain(Some(0))
        .collect::<Vec<_>>();
    let message = std::ffi::OsStr::new(message)
        .encode_wide()
        .chain(Some(0))
        .collect::<Vec<_>>();

    unsafe {
        MessageBoxW(
            std::ptr::null_mut(),
            message.as_ptr(),
            title.as_ptr(),
            MB_OK | MB_ICONERROR,
        );
    }
}

#[cfg(not(target_os = "windows"))]
fn show_error(title: &str, message: &str) {
    eprintln!("{title}: {message}");
}
