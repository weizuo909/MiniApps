use crate::model::{BackupInfo, PromptBookProject, RecentProject, SaveResult, APP_VERSION};
use chrono::{DateTime, Utc};
use fs2::FileExt;
use sha2::{Digest, Sha256};
use std::env;
use std::ffi::OsStr;
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

#[cfg(windows)]
use std::os::windows::ffi::OsStrExt;
#[cfg(windows)]
use windows_sys::Win32::Storage::FileSystem::{
    MoveFileExW, MOVEFILE_REPLACE_EXISTING, MOVEFILE_WRITE_THROUGH,
};

pub struct ProjectLock {
    pub project_path: PathBuf,
    #[allow(dead_code)]
    file: File,
}

impl ProjectLock {
    pub fn acquire(project_path: &Path) -> Result<Self, String> {
        ensure_promptbook_extension(project_path)?;
        migrate_visible_sidecars(project_path)?;
        let lock_path = internal_lock_path(project_path);
        if let Some(parent) = lock_path.parent() {
            fs::create_dir_all(parent).map_err(|error| format!("无法创建应用锁目录：{error}"))?;
        }
        let file = OpenOptions::new()
            .create(true)
            .truncate(false)
            .read(true)
            .write(true)
            .open(&lock_path)
            .map_err(|error| format!("无法创建项目锁文件：{error}"))?;
        file.try_lock_exclusive()
            .map_err(|_| format!("该项目已经在其他窗口中打开：{}", project_path.display()))?;
        Ok(Self {
            project_path: normalize_path(project_path),
            file,
        })
    }
}

pub fn normalize_path(path: &Path) -> PathBuf {
    let normalized = fs::canonicalize(path).or_else(|_| {
        let parent = path.parent().ok_or(std::io::Error::new(
            std::io::ErrorKind::InvalidInput,
            "path has no parent",
        ))?;
        let file_name = path.file_name().ok_or(std::io::Error::new(
            std::io::ErrorKind::InvalidInput,
            "path has no file name",
        ))?;
        fs::canonicalize(parent).map(|canonical_parent| canonical_parent.join(file_name))
    });
    strip_windows_verbatim_prefix(normalized.unwrap_or_else(|_| path.to_path_buf()))
}

#[cfg(windows)]
fn strip_windows_verbatim_prefix(path: PathBuf) -> PathBuf {
    let value = path.to_string_lossy();
    if let Some(rest) = value.strip_prefix(r"\\?\UNC\") {
        PathBuf::from(format!(r"\\{rest}"))
    } else if let Some(rest) = value.strip_prefix(r"\\?\") {
        PathBuf::from(rest)
    } else {
        path
    }
}

#[cfg(not(windows))]
fn strip_windows_verbatim_prefix(path: PathBuf) -> PathBuf {
    path
}

pub fn ensure_promptbook_extension(path: &Path) -> Result<(), String> {
    let is_promptbook = path
        .extension()
        .and_then(OsStr::to_str)
        .map(|ext| ext.eq_ignore_ascii_case("promptbook"))
        .unwrap_or(false);
    if !is_promptbook {
        return Err("项目文件必须使用 .promptbook 扩展名".into());
    }
    Ok(())
}

fn legacy_sidecar_lock_path(project_path: &Path) -> PathBuf {
    PathBuf::from(format!("{}.lock", project_path.display()))
}

#[cfg(test)]
fn app_state_root() -> PathBuf {
    env::temp_dir().join("PromptBook-Studio-test-state")
}

#[cfg(not(test))]
fn app_state_root() -> PathBuf {
    env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(env::temp_dir)
        .join("PromptBook Studio")
        .join("project-state")
}

fn project_state_dir(project_path: &Path) -> PathBuf {
    let normalized = normalize_path(project_path).to_string_lossy().to_string();
    #[cfg(windows)]
    let identity = normalized.to_lowercase();
    #[cfg(not(windows))]
    let identity = normalized;
    app_state_root().join(hex::encode(Sha256::digest(identity.as_bytes())))
}

fn internal_lock_path(project_path: &Path) -> PathBuf {
    project_state_dir(project_path).join("project.lock")
}

fn backup_dir(project_path: &Path) -> PathBuf {
    project_state_dir(project_path).join("backups")
}

fn legacy_backup_paths(path: &Path) -> Result<Vec<PathBuf>, String> {
    let parent = path
        .parent()
        .ok_or_else(|| "项目路径缺少父目录".to_string())?;
    let base = path
        .file_name()
        .and_then(OsStr::to_str)
        .ok_or_else(|| "项目文件名无效".to_string())?;
    let prefix = format!("{base}.");
    if !parent.exists() {
        return Ok(Vec::new());
    }
    let mut paths = Vec::new();
    for entry in fs::read_dir(parent).map_err(|error| format!("无法读取项目目录：{error}"))?
    {
        let entry = entry.map_err(|error| format!("无法读取备份项：{error}"))?;
        let name = entry.file_name().to_string_lossy().to_string();
        if entry.path().is_file() && name.starts_with(&prefix) && name.ends_with(".bak") {
            paths.push(entry.path());
        }
    }
    Ok(paths)
}

fn migrate_legacy_backups(path: &Path) -> Result<(), String> {
    let legacy = legacy_backup_paths(path)?;
    if legacy.is_empty() {
        return Ok(());
    }
    let destination_dir = backup_dir(path);
    fs::create_dir_all(&destination_dir)
        .map_err(|error| format!("无法创建应用备份目录：{error}"))?;
    for source in legacy {
        let bytes = fs::read(&source).map_err(|error| format!("无法读取旧备份：{error}"))?;
        PromptBookProject::from_json_bytes(&bytes)
            .map_err(|error| format!("旧备份不是有效项目，已停止迁移：{error}"))?;
        let destination = destination_dir.join(format!("legacy-{}.bak", fingerprint_bytes(&bytes)));
        if destination.exists() {
            let existing =
                fs::read(&destination).map_err(|error| format!("无法核对已迁移备份：{error}"))?;
            if existing != bytes {
                return Err("应用备份目录中存在同名但内容不同的文件".into());
            }
        } else {
            write_synced_file(&destination, &bytes)?;
        }
        fs::remove_file(&source).map_err(|error| {
            format!(
                "备份已复制到应用数据目录，但无法移除项目旁的旧备份 {}：{error}",
                source.display()
            )
        })?;
    }
    Ok(())
}

fn remove_legacy_lock_if_unused(path: &Path) -> Result<(), String> {
    let legacy_lock = legacy_sidecar_lock_path(path);
    if !legacy_lock.exists() {
        return Ok(());
    }
    let file = OpenOptions::new()
        .read(true)
        .write(true)
        .open(&legacy_lock)
        .map_err(|error| format!("无法检查旧项目锁：{error}"))?;
    file.try_lock_exclusive()
        .map_err(|_| format!("该项目正在由旧版本程序编辑：{}", path.display()))?;
    FileExt::unlock(&file).map_err(|error| format!("无法释放旧项目锁：{error}"))?;
    drop(file);
    fs::remove_file(&legacy_lock).map_err(|error| format!("无法清理旧项目锁：{error}"))
}

pub fn migrate_visible_sidecars(path: &Path) -> Result<(), String> {
    migrate_legacy_backups(path)?;
    remove_legacy_lock_if_unused(path)
}

pub fn fingerprint_bytes(bytes: &[u8]) -> String {
    hex::encode(Sha256::digest(bytes))
}

pub fn write_atomic_untracked(path: &Path, bytes: &[u8]) -> Result<(), String> {
    let parent = path
        .parent()
        .ok_or_else(|| "目标路径缺少父目录".to_string())?;
    fs::create_dir_all(parent).map_err(|error| format!("无法创建目标目录：{error}"))?;
    let temp_path = unique_temp_path(path);
    write_synced_file(&temp_path, bytes)?;
    atomic_replace(&temp_path, path).map_err(|error| {
        format!(
            "无法原子写入文件：{error}。临时文件位于 {}",
            temp_path.display()
        )
    })
}

pub fn read_project(path: &Path) -> Result<(PromptBookProject, String), String> {
    ensure_promptbook_extension(path)?;
    let bytes = fs::read(path).map_err(|error| format!("无法读取项目文件：{error}"))?;
    let project = PromptBookProject::from_json_bytes(&bytes)
        .map_err(|error| format!("项目文件无效：{error}"))?;
    Ok((project, fingerprint_bytes(&bytes)))
}

pub fn write_new_project(path: &Path, project: &PromptBookProject) -> Result<SaveResult, String> {
    ensure_promptbook_extension(path)?;
    if path.exists() {
        return Err(format!(
            "目标项目已存在，请选择其他文件名：{}",
            path.display()
        ));
    }
    write_project_internal(path, None, project, false)
}

pub fn save_project(
    path: &Path,
    expected_fingerprint: Option<&str>,
    project: &PromptBookProject,
) -> Result<SaveResult, String> {
    ensure_promptbook_extension(path)?;
    write_project_internal(path, expected_fingerprint, project, true)
}

fn write_project_internal(
    path: &Path,
    expected_fingerprint: Option<&str>,
    project: &PromptBookProject,
    create_backup: bool,
) -> Result<SaveResult, String> {
    project.validate()?;
    let parent = path
        .parent()
        .ok_or_else(|| "项目路径缺少父目录".to_string())?;
    fs::create_dir_all(parent).map_err(|error| format!("无法创建项目目录：{error}"))?;

    if path.exists() {
        let current_bytes = fs::read(path).map_err(|error| format!("无法核对磁盘项目：{error}"))?;
        let current_fingerprint = fingerprint_bytes(&current_bytes);
        if let Some(expected) = expected_fingerprint {
            if !expected.is_empty() && expected != current_fingerprint {
                return Err(
                    "PROJECT_CONFLICT: 磁盘文件已被外部修改，请重新载入或另存为新版本".into(),
                );
            }
        }
    }

    let mut next = project.clone();
    next.schema_version = crate::model::SCHEMA_VERSION;
    next.metadata.revision = next.metadata.revision.saturating_add(1);
    next.metadata.updated_at = Utc::now().to_rfc3339();
    next.metadata.app_version = APP_VERSION.to_string();
    next.validate()?;

    let mut bytes =
        serde_json::to_vec_pretty(&next).map_err(|error| format!("无法序列化项目：{error}"))?;
    bytes.push(b'\n');
    let reparsed: PromptBookProject =
        serde_json::from_slice(&bytes).map_err(|error| format!("保存前项目校验失败：{error}"))?;
    reparsed.validate()?;

    let temp_path = unique_temp_path(path);
    write_synced_file(&temp_path, &bytes)?;

    let backup_created = if create_backup && path.exists() {
        Some(create_append_only_backup(path)?)
    } else {
        None
    };

    if let Err(error) = atomic_replace(&temp_path, path) {
        return Err(format!(
            "原子替换项目失败：{error}。原文件仍保留，临时文件位于 {}",
            temp_path.display()
        ));
    }

    if create_backup {
        let _ = prune_backups(path, 3);
    }

    let saved_at = next.metadata.updated_at.clone();
    Ok(SaveResult {
        path: path.to_string_lossy().to_string(),
        fingerprint: fingerprint_bytes(&bytes),
        revision: next.metadata.revision,
        saved_at,
        backup_created: backup_created.map(|value| value.to_string_lossy().to_string()),
    })
}

pub fn restore_backup(project_path: &Path, backup_path: &Path) -> Result<SaveResult, String> {
    let requested = normalize_path(backup_path);
    let belongs_to_project = list_backups(project_path)?.into_iter().any(|backup| {
        normalize_path(Path::new(&backup.path))
            .to_string_lossy()
            .eq_ignore_ascii_case(&requested.to_string_lossy())
    });
    if !belongs_to_project {
        return Err("所选文件不属于当前项目的备份链".into());
    }
    let backup_bytes = fs::read(backup_path).map_err(|error| format!("无法读取备份：{error}"))?;
    let project = PromptBookProject::from_json_bytes(&backup_bytes)
        .map_err(|error| format!("备份不是有效项目：{error}"))?;
    let current_fingerprint = if project_path.exists() {
        Some(fingerprint_bytes(
            &fs::read(project_path).map_err(|error| format!("无法读取当前项目：{error}"))?,
        ))
    } else {
        None
    };
    save_project(project_path, current_fingerprint.as_deref(), &project)
}

fn write_synced_file(path: &Path, bytes: &[u8]) -> Result<(), String> {
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(path)
        .map_err(|error| format!("无法创建临时文件：{error}"))?;
    file.write_all(bytes)
        .map_err(|error| format!("无法写入临时文件：{error}"))?;
    file.sync_all()
        .map_err(|error| format!("无法刷新临时文件：{error}"))
}

fn unique_temp_path(path: &Path) -> PathBuf {
    PathBuf::from(format!("{}.{}.tmp", path.display(), uuid::Uuid::new_v4()))
}

fn create_append_only_backup(path: &Path) -> Result<PathBuf, String> {
    let stamp = Utc::now().format("%Y%m%d-%H%M%S-%6f");
    let directory = backup_dir(path);
    fs::create_dir_all(&directory).map_err(|error| format!("无法创建应用备份目录：{error}"))?;
    let backup_path = directory.join(format!("{}-{}.bak", stamp, uuid::Uuid::new_v4().simple()));
    let bytes = fs::read(path).map_err(|error| format!("无法读取待备份项目：{error}"))?;
    PromptBookProject::from_json_bytes(&bytes)
        .map_err(|error| format!("当前项目损坏，已停止覆盖：{error}"))?;
    write_synced_file(&backup_path, &bytes)?;
    Ok(backup_path)
}

pub fn list_backups(path: &Path) -> Result<Vec<BackupInfo>, String> {
    migrate_legacy_backups(path)?;
    let directory = backup_dir(path);
    let mut backups = Vec::new();
    if !directory.exists() {
        return Ok(backups);
    }
    for entry in fs::read_dir(&directory).map_err(|error| format!("无法读取备份目录：{error}"))?
    {
        let entry = entry.map_err(|error| format!("无法读取备份项：{error}"))?;
        let file_name = entry.file_name().to_string_lossy().to_string();
        if !entry.path().is_file() || !file_name.ends_with(".bak") {
            continue;
        }
        let metadata = entry
            .metadata()
            .map_err(|error| format!("无法读取备份属性：{error}"))?;
        let modified: DateTime<Utc> = metadata
            .modified()
            .unwrap_or(std::time::SystemTime::UNIX_EPOCH)
            .into();
        backups.push(BackupInfo {
            path: entry.path().to_string_lossy().to_string(),
            file_name,
            created_at: modified.to_rfc3339(),
            size: metadata.len(),
        });
    }
    backups.sort_by(|a, b| b.created_at.cmp(&a.created_at));
    Ok(backups)
}

fn prune_backups(path: &Path, keep: usize) -> Result<(), String> {
    for backup in list_backups(path)?.into_iter().skip(keep) {
        fs::remove_file(&backup.path).map_err(|error| format!("无法清理旧备份：{error}"))?;
    }
    Ok(())
}

#[cfg(windows)]
fn atomic_replace(from: &Path, to: &Path) -> Result<(), std::io::Error> {
    let from_wide: Vec<u16> = from.as_os_str().encode_wide().chain(Some(0)).collect();
    let to_wide: Vec<u16> = to.as_os_str().encode_wide().chain(Some(0)).collect();
    let result = unsafe {
        MoveFileExW(
            from_wide.as_ptr(),
            to_wide.as_ptr(),
            MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH,
        )
    };
    if result == 0 {
        Err(std::io::Error::last_os_error())
    } else {
        Ok(())
    }
}

#[cfg(not(windows))]
fn atomic_replace(from: &Path, to: &Path) -> Result<(), std::io::Error> {
    if to.exists() {
        fs::remove_file(to)?;
    }
    fs::rename(from, to)
}

pub fn cleanup_stale_temps(path: &Path) -> Result<Vec<String>, String> {
    let parent = path
        .parent()
        .ok_or_else(|| "项目路径缺少父目录".to_string())?;
    let base = path
        .file_name()
        .and_then(OsStr::to_str)
        .ok_or_else(|| "项目文件名无效".to_string())?;
    let prefix = format!("{base}.");
    let mut warnings = Vec::new();
    if !parent.exists() {
        return Ok(warnings);
    }
    for entry in fs::read_dir(parent).map_err(|error| format!("无法扫描临时文件：{error}"))?
    {
        let entry = entry.map_err(|error| format!("无法读取临时文件项：{error}"))?;
        let name = entry.file_name().to_string_lossy().to_string();
        if name.starts_with(&prefix) && name.ends_with(".tmp") {
            let mut bytes = Vec::new();
            if File::open(entry.path())
                .and_then(|mut file| file.read_to_end(&mut bytes))
                .is_ok()
                && PromptBookProject::from_json_bytes(&bytes).is_ok()
            {
                warnings.push(format!(
                    "发现上次异常退出留下的可恢复临时文件：{}",
                    entry.path().display()
                ));
            } else {
                let _ = fs::remove_file(entry.path());
            }
        }
    }
    Ok(warnings)
}

pub fn read_recent(path: &Path) -> Vec<RecentProject> {
    let bytes = match fs::read(path) {
        Ok(value) => value,
        Err(_) => return Vec::new(),
    };
    let mut items: Vec<RecentProject> = serde_json::from_slice(&bytes).unwrap_or_default();
    for item in &mut items {
        item.exists = Path::new(&item.path).exists();
    }
    items
}

pub fn write_recent(path: &Path, items: &[RecentProject]) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|error| format!("无法创建应用数据目录：{error}"))?;
    }
    let bytes = serde_json::to_vec_pretty(items)
        .map_err(|error| format!("无法保存最近项目列表：{error}"))?;
    let temp = unique_temp_path(path);
    write_synced_file(&temp, &bytes)?;
    atomic_replace(&temp, path).map_err(|error| format!("无法更新最近项目列表：{error}"))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{runtime_for_rounds, PromptBookProject, PromptDocument, PromptRound};
    use serde_json::json;
    use tempfile::tempdir;

    #[test]
    fn atomic_replacement_preserves_a_valid_project_and_makes_backup() {
        let dir = tempdir().unwrap();
        let path = dir.path().join("项目.promptbook");
        let first = PromptBookProject::new("版本一".into(), Utc::now().to_rfc3339());
        let first_save = write_new_project(&path, &first).unwrap();
        let mut second = first.clone();
        second.metadata.name = "版本二".into();
        let saved = save_project(&path, Some(&first_save.fingerprint), &second).unwrap();
        assert_ne!(saved.fingerprint, first_save.fingerprint);
        let (read_back, _) = read_project(&path).unwrap();
        assert_eq!(read_back.metadata.name, "版本二");
        assert_eq!(list_backups(&path).unwrap().len(), 1);
    }

    #[test]
    fn stale_fingerprint_is_rejected() {
        let dir = tempdir().unwrap();
        let path = dir.path().join("conflict.promptbook");
        let project = PromptBookProject::new("冲突测试".into(), Utc::now().to_rfc3339());
        write_new_project(&path, &project).unwrap();
        let error = save_project(&path, Some("stale"), &project).unwrap_err();
        assert!(error.starts_with("PROJECT_CONFLICT"));
    }

    #[test]
    fn a_second_exclusive_lock_is_rejected() {
        let dir = tempdir().unwrap();
        let path = dir.path().join("locked.promptbook");
        let _first = ProjectLock::acquire(&path).unwrap();
        let error = ProjectLock::acquire(&path)
            .err()
            .expect("second lock must fail");
        assert!(error.contains("已经在其他窗口"));
    }

    #[cfg(windows)]
    #[test]
    fn a_new_project_path_stays_identical_before_and_after_file_creation() {
        let dir = tempdir().unwrap();
        let path = dir.path().join("新建项目.promptbook");
        let lock = ProjectLock::acquire(&path).unwrap();
        let project = PromptBookProject::new("新建项目".into(), Utc::now().to_rfc3339());
        write_new_project(&path, &project).unwrap();

        assert_eq!(lock.project_path, normalize_path(&path));
        assert!(!normalize_path(&path).to_string_lossy().starts_with(r"\\?\"));
    }

    #[test]
    fn backup_retention_keeps_only_three_append_only_files() {
        let dir = tempdir().unwrap();
        let path = dir.path().join("backups.promptbook");
        let mut project = PromptBookProject::new("备份".into(), Utc::now().to_rfc3339());
        let mut result = write_new_project(&path, &project).unwrap();
        for index in 0..5 {
            project.metadata.name = format!("备份 {index}");
            result = save_project(&path, Some(&result.fingerprint), &project).unwrap();
        }
        assert_eq!(list_backups(&path).unwrap().len(), 3);
    }

    #[test]
    fn project_folder_contains_only_the_editable_document() {
        let dir = tempdir().unwrap();
        let path = dir.path().join("像Word一样.promptbook");
        let _lock = ProjectLock::acquire(&path).unwrap();
        let mut project = PromptBookProject::new("单文件项目".into(), Utc::now().to_rfc3339());
        let first = write_new_project(&path, &project).unwrap();
        project.metadata.name = "已修改".into();
        save_project(&path, Some(&first.fingerprint), &project).unwrap();

        let mut names: Vec<String> = fs::read_dir(dir.path())
            .unwrap()
            .map(|entry| entry.unwrap().file_name().to_string_lossy().to_string())
            .collect();
        names.sort();
        assert_eq!(names, vec!["像Word一样.promptbook"]);
        assert_eq!(list_backups(&path).unwrap().len(), 1);
    }

    #[test]
    fn visible_legacy_backup_is_migrated_out_of_the_project_folder() {
        let dir = tempdir().unwrap();
        let path = dir.path().join("旧项目.promptbook");
        let project = PromptBookProject::new("旧项目".into(), Utc::now().to_rfc3339());
        write_new_project(&path, &project).unwrap();
        let legacy = PathBuf::from(format!("{}.20260730-010203-000001-old.bak", path.display()));
        fs::copy(&path, &legacy).unwrap();

        let backups = list_backups(&path).unwrap();

        assert_eq!(backups.len(), 1);
        assert!(!legacy.exists());
        assert!(Path::new(&backups[0].path).is_file());
        assert_ne!(Path::new(&backups[0].path).parent(), path.parent());
    }

    #[test]
    fn restore_rejects_a_project_outside_the_active_backup_chain() {
        let dir = tempdir().unwrap();
        let path = dir.path().join("active.promptbook");
        let unrelated = dir.path().join("unrelated.promptbook");
        let project = PromptBookProject::new("当前项目".into(), Utc::now().to_rfc3339());
        let other = PromptBookProject::new("其他项目".into(), Utc::now().to_rfc3339());
        write_new_project(&path, &project).unwrap();
        write_new_project(&unrelated, &other).unwrap();
        let error = restore_backup(&path, &unrelated).expect_err("unrelated file must be rejected");
        assert!(error.contains("不属于当前项目"));
    }

    #[test]
    fn separate_project_files_keep_ids_content_and_backup_chains_independent() {
        let dir = tempdir().unwrap();
        let first_path = dir.path().join("first.promptbook");
        let second_path = dir.path().join("second.promptbook");
        let first = PromptBookProject::new("原版本".into(), Utc::now().to_rfc3339());
        let mut second = first.clone();
        second.project_id = uuid::Uuid::new_v4().to_string();
        second.metadata.name = "新版本".into();
        write_new_project(&first_path, &first).unwrap();
        let second_saved = write_new_project(&second_path, &second).unwrap();
        second.metadata.name = "新版本已修改".into();
        save_project(&second_path, Some(&second_saved.fingerprint), &second).unwrap();

        let (first_after, _) = read_project(&first_path).unwrap();
        let (second_after, _) = read_project(&second_path).unwrap();
        assert_ne!(first_after.project_id, second_after.project_id);
        assert_eq!(first_after.metadata.name, "原版本");
        assert_eq!(second_after.metadata.name, "新版本已修改");
        assert!(list_backups(&first_path).unwrap().is_empty());
        assert_eq!(list_backups(&second_path).unwrap().len(), 1);
    }

    #[test]
    fn large_project_serialization_and_save_meets_local_target() {
        let dir = tempdir().unwrap();
        let path = dir.path().join("large.promptbook");
        let mut project = PromptBookProject::new("大型项目".into(), Utc::now().to_rfc3339());
        for document_index in 0..50 {
            let rounds: Vec<PromptRound> = (0..200)
                .map(|round_index| PromptRound {
                    id: format!("r-{document_index}-{round_index}"),
                    title: format!("第 {} 轮", round_index + 1),
                    content: json!({"type":"doc","content":[{"type":"paragraph","content":[{"type":"text","text":"性能测试正文"}]}]}),
                })
                .collect();
            let runtime = runtime_for_rounds(&rounds);
            project.documents.push(PromptDocument {
                id: format!("d-{document_index}"),
                title: format!("题型 {}", document_index + 1),
                icon: "📘".into(),
                rounds,
                variables: Vec::new(),
                runtime,
            });
        }
        let started = std::time::Instant::now();
        write_new_project(&path, &project).unwrap();
        // Schema v5 persists one runtime record per round, so this fixture now
        // validates and serializes roughly twice as much structured data.
        assert!(started.elapsed() < std::time::Duration::from_millis(1_000));
    }
}
