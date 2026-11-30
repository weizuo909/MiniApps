use crate::delivery;
use crate::migration;
use crate::model::{
    BackupInfo, ExportResult, ImportReport, OpenedProject, ProjectPackage, PromptBookProject,
    RecentProject, SaveResult, StartupRecoveryInfo, APP_VERSION,
};
use crate::project_package;
use crate::storage::{self, ProjectLock};
use chrono::Utc;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use tauri::{AppHandle, Manager, State};

#[derive(Default)]
pub struct AppState {
    open_project: Mutex<Option<ProjectLock>>,
    pending_open_path: Mutex<Option<String>>,
}

impl AppState {
    pub fn with_pending_open_path(path: Option<String>) -> Self {
        Self {
            open_project: Mutex::new(None),
            pending_open_path: Mutex::new(path),
        }
    }

    pub fn set_pending_open_path(&self, path: String) -> Result<(), String> {
        *self
            .pending_open_path
            .lock()
            .map_err(|_| "待打开项目状态异常".to_string())? = Some(path);
        Ok(())
    }
}

fn recent_file(app: &AppHandle) -> Result<PathBuf, String> {
    Ok(app
        .path()
        .app_data_dir()
        .map_err(|error| format!("无法定位应用数据目录：{error}"))?
        .join("recent-projects.json"))
}

fn add_recent(app: &AppHandle, project_path: &Path, project_name: &str) -> Result<(), String> {
    let recent_path = recent_file(app)?;
    let normalized = storage::normalize_path(project_path)
        .to_string_lossy()
        .to_string();
    let mut items = storage::read_recent(&recent_path);
    items.retain(|item| !item.path.eq_ignore_ascii_case(&normalized));
    items.insert(
        0,
        RecentProject {
            path: normalized,
            name: project_name.to_string(),
            last_opened_at: Utc::now().to_rfc3339(),
            exists: true,
        },
    );
    items.truncate(12);
    storage::write_recent(&recent_path, &items)
}

fn opened(
    path: &Path,
    project: PromptBookProject,
    fingerprint: String,
    warnings: Vec<String>,
) -> OpenedProject {
    OpenedProject {
        path: storage::normalize_path(path).to_string_lossy().to_string(),
        fingerprint,
        project,
        warnings,
    }
}

fn verify_active_path(state: &State<'_, AppState>, path: &Path) -> Result<(), String> {
    let guard = state
        .open_project
        .lock()
        .map_err(|_| "项目锁状态异常".to_string())?;
    let active = guard
        .as_ref()
        .ok_or_else(|| "当前没有已打开项目".to_string())?;
    if !active
        .project_path
        .to_string_lossy()
        .eq_ignore_ascii_case(&storage::normalize_path(path).to_string_lossy())
    {
        return Err("保存目标不是当前已锁定项目，已阻止覆盖".into());
    }
    Ok(())
}

#[tauri::command]
pub fn get_recent_projects(app: AppHandle) -> Result<Vec<RecentProject>, String> {
    Ok(storage::read_recent(&recent_file(&app)?))
}

#[tauri::command]
pub fn remove_recent_project(app: AppHandle, path: String) -> Result<(), String> {
    let recent_path = recent_file(&app)?;
    let mut items = storage::read_recent(&recent_path);
    items.retain(|item| !item.path.eq_ignore_ascii_case(&path));
    storage::write_recent(&recent_path, &items)
}

#[tauri::command]
pub fn take_pending_open_path(state: State<'_, AppState>) -> Result<Option<String>, String> {
    Ok(state
        .pending_open_path
        .lock()
        .map_err(|_| "待打开项目状态异常".to_string())?
        .take())
}

#[tauri::command]
pub fn startup_recovery_scan(app: AppHandle) -> Result<Vec<StartupRecoveryInfo>, String> {
    let recent_path = recent_file(&app)?;
    let items = storage::read_recent(&recent_path);
    let mut pruned_paths = Vec::new();
    let mut recovery = Vec::new();

    for item in items {
        let path = PathBuf::from(&item.path);
        let path_exists = path.exists();
        let warnings = storage::cleanup_stale_temps(&path).unwrap_or_else(|error| vec![error]);
        let backups = storage::list_backups(&path).unwrap_or_default();
        let error = if path_exists {
            storage::read_project(&path).err()
        } else {
            Some("项目文件不存在或已被移动".into())
        };
        let should_report = !warnings.is_empty() || !backups.is_empty() || error.is_some();

        if !should_retain_recent(path_exists, &warnings, &backups) {
            pruned_paths.push(item.path.clone());
        }
        if should_report && (path_exists || !warnings.is_empty() || !backups.is_empty()) {
            recovery.push(StartupRecoveryInfo {
                path: item.path,
                project_readable: error.is_none(),
                warnings,
                backups,
                error,
            });
        }
    }

    if !pruned_paths.is_empty() {
        let latest = storage::read_recent(&recent_path);
        let reconciled = remove_pruned_recent_paths(latest, &pruned_paths);
        storage::write_recent(&recent_path, &reconciled)?;
    }
    Ok(recovery)
}

fn should_retain_recent(path_exists: bool, warnings: &[String], backups: &[BackupInfo]) -> bool {
    path_exists || !warnings.is_empty() || !backups.is_empty()
}

fn remove_pruned_recent_paths(
    mut latest: Vec<RecentProject>,
    pruned_paths: &[String],
) -> Vec<RecentProject> {
    latest.retain(|item| {
        !pruned_paths
            .iter()
            .any(|path| item.path.eq_ignore_ascii_case(path))
    });
    latest
}

#[tauri::command]
pub fn create_project(
    app: AppHandle,
    state: State<'_, AppState>,
    path: String,
    name: String,
    overwrite_existing: bool,
) -> Result<OpenedProject, String> {
    let path = PathBuf::from(path);
    let normalized = storage::normalize_path(&path);
    let same_active_path = {
        let guard = state
            .open_project
            .lock()
            .map_err(|_| "项目锁状态异常".to_string())?;
        guard.as_ref().is_some_and(|active| {
            active
                .project_path
                .to_string_lossy()
                .eq_ignore_ascii_case(&normalized.to_string_lossy())
        })
    };
    let new_lock = if same_active_path {
        None
    } else {
        Some(ProjectLock::acquire(&path)?)
    };
    let project = PromptBookProject::new(name.trim().to_string(), Utc::now().to_rfc3339());
    persist_created_project(&path, &project, overwrite_existing)?;
    let (project, fingerprint) = storage::read_project(&path)?;
    if let Some(lock) = new_lock {
        *state
            .open_project
            .lock()
            .map_err(|_| "项目锁状态异常".to_string())? = Some(lock);
    }
    add_recent(&app, &path, &project.metadata.name)?;
    Ok(opened(&path, project, fingerprint, Vec::new()))
}

fn persist_created_project(
    path: &Path,
    project: &PromptBookProject,
    overwrite_existing: bool,
) -> Result<SaveResult, String> {
    if !path.exists() {
        return storage::write_new_project(path, project);
    }
    if !overwrite_existing {
        return Err(format!(
            "目标工程文件已存在，但没有收到覆盖确认：{}",
            path.display()
        ));
    }
    storage::save_project(path, None, project)
        .map_err(|error| format!("无法安全备份并覆盖原工程，原文件仍保留：{error}"))
}

#[tauri::command]
pub fn open_project(
    app: AppHandle,
    state: State<'_, AppState>,
    path: String,
) -> Result<OpenedProject, String> {
    let path = PathBuf::from(path);
    {
        let guard = state
            .open_project
            .lock()
            .map_err(|_| "项目锁状态异常".to_string())?;
        if let Some(active) = guard.as_ref() {
            if active
                .project_path
                .to_string_lossy()
                .eq_ignore_ascii_case(&storage::normalize_path(&path).to_string_lossy())
            {
                let (project, fingerprint) = storage::read_project(&path)?;
                return Ok(opened(
                    &path,
                    project,
                    fingerprint,
                    storage::cleanup_stale_temps(&path)?,
                ));
            }
        }
    }
    let lock = ProjectLock::acquire(&path)?;
    let (project, fingerprint) = storage::read_project(&path)?;
    let warnings = storage::cleanup_stale_temps(&path)?;
    *state
        .open_project
        .lock()
        .map_err(|_| "项目锁状态异常".to_string())? = Some(lock);
    add_recent(&app, &path, &project.metadata.name)?;
    Ok(opened(&path, project, fingerprint, warnings))
}

#[tauri::command]
pub fn save_project(
    state: State<'_, AppState>,
    path: String,
    expected_fingerprint: String,
    mut project: PromptBookProject,
) -> Result<SaveResult, String> {
    let path = PathBuf::from(path);
    verify_active_path(&state, &path)?;
    project.metadata.app_version = APP_VERSION.into();
    storage::save_project(&path, Some(&expected_fingerprint), &project)
}

#[tauri::command]
pub fn save_project_as_new_version(
    app: AppHandle,
    state: State<'_, AppState>,
    path: String,
    mut project: PromptBookProject,
) -> Result<OpenedProject, String> {
    let path = PathBuf::from(path);
    let lock = ProjectLock::acquire(&path)?;
    let now = Utc::now().to_rfc3339();
    project.project_id = uuid::Uuid::new_v4().to_string();
    project.metadata.created_at = now.clone();
    project.metadata.updated_at = now;
    project.metadata.revision = 1;
    project.metadata.app_version = APP_VERSION.into();
    storage::write_new_project(&path, &project)?;
    let (project, fingerprint) = storage::read_project(&path)?;
    *state
        .open_project
        .lock()
        .map_err(|_| "项目锁状态异常".to_string())? = Some(lock);
    add_recent(&app, &path, &project.metadata.name)?;
    Ok(opened(&path, project, fingerprint, Vec::new()))
}

#[tauri::command]
pub fn list_backups(path: String) -> Result<Vec<BackupInfo>, String> {
    storage::list_backups(Path::new(&path))
}

#[tauri::command]
pub fn restore_backup(
    state: State<'_, AppState>,
    path: String,
    backup_path: String,
) -> Result<OpenedProject, String> {
    let path = PathBuf::from(path);
    verify_active_path(&state, &path)?;
    storage::restore_backup(&path, Path::new(&backup_path))?;
    let (project, fingerprint) = storage::read_project(&path)?;
    Ok(opened(
        &path,
        project,
        fingerprint,
        vec!["已从备份恢复；恢复前的当前版本也已保留为备份".into()],
    ))
}

#[tauri::command]
pub fn import_legacy_html(
    app: AppHandle,
    state: State<'_, AppState>,
    source_path: String,
    target_path: String,
) -> Result<ImportReport, String> {
    let source = PathBuf::from(&source_path);
    let target = PathBuf::from(&target_path);
    if source == target {
        return Err("导入目标不能覆盖旧版 HTML 源文件".into());
    }
    let outcome = migration::import_html(&source)?;
    let lock = ProjectLock::acquire(&target)?;
    storage::write_new_project(&target, &outcome.project)?;
    let (project, fingerprint) = storage::read_project(&target)?;
    let opened_project = opened(
        &target,
        project.clone(),
        fingerprint,
        outcome.warnings.clone(),
    );
    *state
        .open_project
        .lock()
        .map_err(|_| "项目锁状态异常".to_string())? = Some(lock);
    add_recent(&app, &target, &project.metadata.name)?;
    Ok(ImportReport {
        source_path,
        target_path: storage::normalize_path(&target)
            .to_string_lossy()
            .to_string(),
        opened: opened_project,
        document_count: project.documents.len(),
        round_count: project
            .documents
            .iter()
            .map(|document| document.rounds.len())
            .sum(),
        filtered_items: outcome.filtered_items,
        warnings: outcome.warnings,
        content_sha256: outcome.content_sha256,
    })
}

#[tauri::command]
pub fn export_delivery_html(
    path: String,
    project: PromptBookProject,
) -> Result<ExportResult, String> {
    let path = PathBuf::from(path);
    let is_html = path
        .extension()
        .and_then(|value| value.to_str())
        .map(|value| value.eq_ignore_ascii_case("html") || value.eq_ignore_ascii_case("htm"))
        .unwrap_or(false);
    if !is_html {
        return Err("交付文件必须使用 .html 扩展名".into());
    }
    delivery::export_delivery(&path, &project)
}

#[tauri::command]
pub fn write_project_package(path: String, payload: ProjectPackage) -> Result<(), String> {
    project_package::write(Path::new(&path), &payload)
}

#[tauri::command]
pub fn read_project_package(path: String) -> Result<ProjectPackage, String> {
    project_package::read(Path::new(&path))
}

#[tauri::command]
pub fn close_project(state: State<'_, AppState>) -> Result<(), String> {
    *state
        .open_project
        .lock()
        .map_err(|_| "项目锁状态异常".to_string())? = None;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::tempdir;

    #[test]
    fn stale_recent_without_recovery_is_pruned_but_backup_entry_is_retained() {
        assert!(!should_retain_recent(false, &[], &[]));
        assert!(should_retain_recent(
            false,
            &[],
            &[BackupInfo {
                path: "backup.bak".into(),
                file_name: "backup.bak".into(),
                created_at: "2026-08-20T00:00:00Z".into(),
                size: 128,
            }]
        ));
        assert!(should_retain_recent(
            false,
            &["存在可恢复临时文件".into()],
            &[]
        ));
        assert!(should_retain_recent(true, &[], &[]));
    }

    #[test]
    fn confirmed_overwrite_backs_up_the_old_project_and_creates_a_new_identity() {
        let dir = tempdir().unwrap();
        let existing = dir.path().join("已有工程.promptbook");
        let old = PromptBookProject::new("旧工程".into(), "2026-08-20T00:00:00Z".into());
        storage::write_new_project(&existing, &old).unwrap();
        let (old_on_disk, _) = storage::read_project(&existing).unwrap();
        let old_bytes = std::fs::read(&existing).unwrap();

        let replacement = PromptBookProject::new("全新工程".into(), "2026-08-25T00:00:00Z".into());
        let error = persist_created_project(&existing, &replacement, false).unwrap_err();
        assert!(error.contains("没有收到覆盖确认"));
        assert_eq!(std::fs::read(&existing).unwrap(), old_bytes);

        let result = persist_created_project(&existing, &replacement, true).unwrap();
        let (new_on_disk, _) = storage::read_project(&existing).unwrap();
        assert_eq!(new_on_disk.metadata.name, "全新工程");
        assert_ne!(new_on_disk.project_id, old_on_disk.project_id);
        assert!(result.backup_created.is_some());
        let backups = storage::list_backups(&existing).unwrap();
        assert_eq!(backups.len(), 1);
        let backup_bytes = std::fs::read(&backups[0].path).unwrap();
        let backup = PromptBookProject::from_json_bytes(&backup_bytes).unwrap();
        assert_eq!(backup.project_id, old_on_disk.project_id);
    }

    #[test]
    fn recovery_cleanup_preserves_a_recent_added_after_the_scan_started() {
        let recent = |path: &str| RecentProject {
            path: path.into(),
            name: path.into(),
            last_opened_at: "2026-08-25T00:00:00Z".into(),
            exists: true,
        };
        let latest = vec![recent("new.promptbook"), recent("stale.promptbook")];
        let reconciled = remove_pruned_recent_paths(latest, &["STALE.promptbook".into()]);
        assert_eq!(reconciled.len(), 1);
        assert_eq!(reconciled[0].path, "new.promptbook");
    }
}
