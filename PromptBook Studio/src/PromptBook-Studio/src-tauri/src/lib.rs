mod commands;
mod app_preferences;
pub mod delivery;
pub mod migration;
pub mod model;
pub mod project_package;
pub mod storage;

use commands::AppState;
use tauri::{Emitter, Manager};

fn promptbook_argument(args: impl IntoIterator<Item = String>) -> Option<String> {
    args.into_iter()
        .find(|argument| argument.to_ascii_lowercase().ends_with(".promptbook"))
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let initial_project = promptbook_argument(std::env::args().skip(1));
    tauri::Builder::default()
        .manage(AppState::with_pending_open_path(initial_project))
        .setup(|app| {
            app_preferences::initialize(app);
            Ok(())
        })
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_single_instance::init(|app, args, _cwd| {
            if let Some(path) = promptbook_argument(args) {
                if let Some(state) = app.try_state::<AppState>() {
                    let _ = state.set_pending_open_path(path.clone());
                }
                let _ = app.emit("promptbook-open-request", path);
            }
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.show();
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }))
        .invoke_handler(tauri::generate_handler![
            commands::get_recent_projects,
            commands::remove_recent_project,
            commands::take_pending_open_path,
            commands::startup_recovery_scan,
            commands::create_project,
            commands::open_project,
            commands::save_project,
            commands::save_project_as_new_version,
            commands::list_backups,
            commands::restore_backup,
            commands::import_legacy_html,
            commands::export_delivery_html,
            commands::write_project_package,
            commands::read_project_package,
            commands::close_project,
            app_preferences::load_layout_preferences,
            app_preferences::save_layout_preferences,
        ])
        .run(tauri::generate_context!())
        .expect("PromptBook Studio 启动失败");
}

#[cfg(test)]
mod tests {
    use super::promptbook_argument;

    #[test]
    fn detects_promptbook_file_association_argument() {
        let args = vec![
            "--flag".to_string(),
            r"C:\中文 路径\示例.PROMPTBOOK".to_string(),
        ];
        assert_eq!(
            promptbook_argument(args).as_deref(),
            Some(r"C:\中文 路径\示例.PROMPTBOOK")
        );
    }
}
