use serde::{Deserialize, Serialize};
use std::{
    fs,
    path::{Path, PathBuf},
    sync::Mutex,
};
use tauri::{App, Manager, PhysicalPosition, PhysicalSize, State, WebviewWindow, WindowEvent};

const DEFAULT_WIDTH: u32 = 1280;
const DEFAULT_HEIGHT: u32 = 840;
const MIN_WIDTH: u32 = 390;
const MIN_HEIGHT: u32 = 640;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase", default)]
pub struct LayoutPreferences {
    pub edit_sidebar_width: f64,
    pub edit_sidebar_hidden: bool,
    pub run_split_a: f64,
    pub run_split_b: f64,
}

impl Default for LayoutPreferences {
    fn default() -> Self {
        Self {
            edit_sidebar_width: 256.0,
            edit_sidebar_hidden: false,
            run_split_a: 0.24,
            run_split_b: 0.58,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
struct WindowPreferences {
    x: i32,
    y: i32,
    width: u32,
    height: u32,
    maximized: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
#[serde(rename_all = "camelCase", default)]
struct AppPreferences {
    layout: LayoutPreferences,
    window: Option<WindowPreferences>,
}

pub struct PreferencesState {
    path: PathBuf,
    value: Mutex<AppPreferences>,
}

#[derive(Debug, Clone, Copy)]
struct WorkArea {
    x: i32,
    y: i32,
    width: u32,
    height: u32,
}

fn clamp_f64(value: f64, min: f64, max: f64) -> f64 {
    if value.is_finite() { value.max(min).min(max) } else { min }
}

fn normalize_layout(mut layout: LayoutPreferences) -> LayoutPreferences {
    let defaults = LayoutPreferences::default();
    if !layout.edit_sidebar_width.is_finite() {
        layout.edit_sidebar_width = defaults.edit_sidebar_width;
    }
    if !layout.run_split_a.is_finite() {
        layout.run_split_a = defaults.run_split_a;
    }
    if !layout.run_split_b.is_finite() {
        layout.run_split_b = defaults.run_split_b;
    }
    layout.edit_sidebar_width = clamp_f64(layout.edit_sidebar_width, 208.0, 480.0).round();
    layout.run_split_b = clamp_f64(layout.run_split_b, 0.34, 0.86);
    layout.run_split_a = clamp_f64(layout.run_split_a, 0.14, layout.run_split_b - 0.20);
    layout
}

fn read_preferences(path: &Path) -> AppPreferences {
    fs::read(path)
        .ok()
        .and_then(|bytes| serde_json::from_slice::<AppPreferences>(&bytes).ok())
        .map(|mut value| {
            value.layout = normalize_layout(value.layout);
            value
        })
        .unwrap_or_default()
}

fn write_preferences(path: &Path, value: &AppPreferences) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|error| format!("无法创建应用设置目录：{error}"))?;
    }
    let bytes = serde_json::to_vec_pretty(value).map_err(|error| format!("无法序列化界面设置：{error}"))?;
    fs::write(path, bytes).map_err(|error| format!("无法保存界面设置：{error}"))
}

fn intersection_area(rect: &WindowPreferences, area: WorkArea) -> i64 {
    let left = rect.x.max(area.x) as i64;
    let top = rect.y.max(area.y) as i64;
    let right = (rect.x as i64 + rect.width as i64).min(area.x as i64 + area.width as i64);
    let bottom = (rect.y as i64 + rect.height as i64).min(area.y as i64 + area.height as i64);
    (right - left).max(0) * (bottom - top).max(0)
}

fn distance_squared(rect: &WindowPreferences, area: WorkArea) -> i128 {
    let rx = rect.x as i128 * 2 + rect.width as i128;
    let ry = rect.y as i128 * 2 + rect.height as i128;
    let ax = area.x as i128 * 2 + area.width as i128;
    let ay = area.y as i128 * 2 + area.height as i128;
    (rx - ax).pow(2) + (ry - ay).pow(2)
}

fn clamp_window(saved: &WindowPreferences, areas: &[WorkArea]) -> Option<WindowPreferences> {
    let area = areas
        .iter()
        .copied()
        .max_by_key(|area| intersection_area(saved, *area))
        .filter(|area| intersection_area(saved, *area) > 0)
        .or_else(|| areas.iter().copied().min_by_key(|area| distance_squared(saved, *area)))?;
    let max_width = area.width.max(1);
    let max_height = area.height.max(1);
    let min_width = MIN_WIDTH.min(max_width);
    let min_height = MIN_HEIGHT.min(max_height);
    let mut width = saved.width.clamp(min_width, max_width);
    let mut height = saved.height.clamp(min_height, max_height);
    let near_edge = (saved.x - area.x).abs() <= 24 && (saved.y - area.y).abs() <= 24;
    let maximized_like = near_edge
        && width as u64 * 100 >= area.width as u64 * 94
        && height as u64 * 100 >= area.height as u64 * 94;
    if maximized_like {
        width = DEFAULT_WIDTH.min((area.width as f64 * 0.9) as u32).max(min_width);
        height = DEFAULT_HEIGHT.min((area.height as f64 * 0.9) as u32).max(min_height);
    }
    let max_x = area.x.saturating_add(area.width.saturating_sub(width) as i32);
    let max_y = area.y.saturating_add(area.height.saturating_sub(height) as i32);
    let (x, y) = if maximized_like {
        (area.x + (area.width.saturating_sub(width) / 2) as i32, area.y + (area.height.saturating_sub(height) / 2) as i32)
    } else {
        (saved.x.clamp(area.x, max_x), saved.y.clamp(area.y, max_y))
    };
    Some(WindowPreferences { x, y, width, height, maximized: saved.maximized })
}

fn work_areas(window: &WebviewWindow) -> Vec<WorkArea> {
    window
        .available_monitors()
        .unwrap_or_default()
        .into_iter()
        .map(|monitor| {
            let area = monitor.work_area();
            WorkArea { x: area.position.x, y: area.position.y, width: area.size.width, height: area.size.height }
        })
        .collect()
}

fn restore_window(window: &WebviewWindow, saved: Option<&WindowPreferences>) {
    if let Some(saved) = saved.and_then(|value| clamp_window(value, &work_areas(window))) {
        let _ = window.set_size(PhysicalSize::new(saved.width, saved.height));
        let _ = window.set_position(PhysicalPosition::new(saved.x, saved.y));
        if saved.maximized {
            let _ = window.maximize();
        }
    } else {
        let _ = window.center();
    }
    let _ = window.show();
}

fn capture_window(window: &WebviewWindow, state: &PreferencesState, persist: bool) {
    if window.is_minimized().unwrap_or(false) || window.is_fullscreen().unwrap_or(false) {
        return;
    }
    let maximized = window.is_maximized().unwrap_or(false);
    if let Ok(mut value) = state.value.lock() {
        if maximized {
            if let Some(saved) = value.window.as_mut() {
                saved.maximized = true;
            }
        } else if let (Ok(position), Ok(size)) = (window.outer_position(), window.inner_size()) {
            if size.width >= MIN_WIDTH && size.height >= MIN_HEIGHT {
                value.window = Some(WindowPreferences {
                    x: position.x,
                    y: position.y,
                    width: size.width,
                    height: size.height,
                    maximized: false,
                });
            }
        }
        if persist {
            let _ = write_preferences(&state.path, &value);
        }
    }
}

pub fn initialize(app: &mut App) {
    let path = match app.path().app_data_dir() {
        Ok(directory) => directory.join("ui-preferences.json"),
        Err(error) => {
            eprintln!("无法定位界面设置目录：{error}");
            if let Some(window) = app.get_webview_window("main") { let _ = window.show(); }
            return;
        }
    };
    let preferences = read_preferences(&path);
    let saved_window = preferences.window.clone();
    app.manage(PreferencesState { path, value: Mutex::new(preferences) });
    if let Some(window) = app.get_webview_window("main") {
        restore_window(&window, saved_window.as_ref());
        if saved_window.is_none() {
            let state = app.state::<PreferencesState>();
            capture_window(&window, &state, false);
        }
        let app_handle = app.handle().clone();
        let observed = window.clone();
        window.on_window_event(move |event| {
            let state = app_handle.state::<PreferencesState>();
            match event {
                WindowEvent::Resized(_) | WindowEvent::Moved(_) | WindowEvent::ScaleFactorChanged { .. } => capture_window(&observed, &state, false),
                WindowEvent::Focused(false) | WindowEvent::CloseRequested { .. } => capture_window(&observed, &state, true),
                _ => {}
            }
        });
    }
}

#[tauri::command]
pub fn load_layout_preferences(state: State<PreferencesState>) -> Result<LayoutPreferences, String> {
    state
        .value
        .lock()
        .map(|value| value.layout.clone())
        .map_err(|_| "界面设置状态异常".to_string())
}

#[tauri::command]
pub fn save_layout_preferences(state: State<PreferencesState>, preferences: LayoutPreferences) -> Result<(), String> {
    let mut value = state.value.lock().map_err(|_| "界面设置状态异常".to_string())?;
    value.layout = normalize_layout(preferences);
    write_preferences(&state.path, &value)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn offscreen_window_is_clamped_to_nearest_work_area() {
        let saved = WindowPreferences { x: 5000, y: 4000, width: 1000, height: 700, maximized: false };
        let actual = clamp_window(&saved, &[WorkArea { x: 0, y: 0, width: 1920, height: 1040 }]).unwrap();
        assert_eq!(actual.x, 920);
        assert_eq!(actual.y, 340);
        assert_eq!(actual.width, 1000);
        assert_eq!(actual.height, 700);
    }

    #[test]
    fn maximized_like_normal_geometry_falls_back_to_a_smaller_centered_window() {
        let saved = WindowPreferences { x: 0, y: 0, width: 1920, height: 1040, maximized: true };
        let actual = clamp_window(&saved, &[WorkArea { x: 0, y: 0, width: 1920, height: 1040 }]).unwrap();
        assert_eq!((actual.width, actual.height), (1280, 840));
        assert_eq!((actual.x, actual.y), (320, 100));
        assert!(actual.maximized);
    }

    #[test]
    fn layout_values_are_normalized_before_persistence() {
        let actual = normalize_layout(LayoutPreferences { edit_sidebar_width: 900.0, edit_sidebar_hidden: true, run_split_a: 0.8, run_split_b: 0.3 });
        assert_eq!(actual.edit_sidebar_width, 480.0);
        assert!(actual.edit_sidebar_hidden);
        assert!(actual.run_split_a >= 0.14);
        assert!(actual.run_split_b - actual.run_split_a >= 0.20);
    }
}
