use promptbook_studio_lib::{migration, storage};
use serde_json::json;
use std::env;
use std::fs;
use std::path::PathBuf;

fn main() -> Result<(), String> {
    let args: Vec<String> = env::args().collect();
    if args.len() != 3 {
        return Err("用法：generate_project_sample <项目.promptbook> <导入报告.json>".into());
    }
    let source = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .and_then(std::path::Path::parent)
        .ok_or_else(|| "无法定位工作区旧版文件".to_string())?
        .join("90+高分税务提示词手册_本机隔离编辑器_请勿直接发送.html");
    let project_path = PathBuf::from(&args[1]);
    let report_path = PathBuf::from(&args[2]);
    let mut outcome = migration::import_html(&source)?;
    outcome.project.metadata.name = "税务提示词手册".into();
    storage::write_new_project(&project_path, &outcome.project)?;
    let (project, project_sha256) = storage::read_project(&project_path)?;
    let report = json!({
        "sourcePath": source,
        "targetPath": project_path,
        "documentCount": project.documents.len(),
        "roundCount": project.documents.iter().map(|document| document.rounds.len()).sum::<usize>(),
        "filteredItems": outcome.filtered_items,
        "warnings": outcome.warnings,
        "contentSha256": outcome.content_sha256,
        "projectFileSha256": project_sha256,
    });
    if let Some(parent) = report_path.parent() {
        fs::create_dir_all(parent).map_err(|error| format!("无法创建报告目录：{error}"))?;
    }
    fs::write(
        &report_path,
        serde_json::to_vec_pretty(&report).map_err(|error| format!("无法生成报告：{error}"))?,
    )
    .map_err(|error| format!("无法写入报告：{error}"))?;
    Ok(())
}
