use promptbook_studio_lib::{delivery, migration, storage};
use serde_json::json;
use std::env;
use std::fs;
use std::path::PathBuf;

fn main() -> Result<(), String> {
    let args: Vec<String> = env::args().collect();
    if args.len() != 5 {
        return Err(
            "用法：generate_samples <旧HTML> <项目.promptbook> <交付版.html> <导入报告.json>"
                .into(),
        );
    }
    let source = PathBuf::from(&args[1]);
    let project_path = PathBuf::from(&args[2]);
    let delivery_path = PathBuf::from(&args[3]);
    let report_path = PathBuf::from(&args[4]);
    let mut outcome = migration::import_html(&source)?;
    outcome.project.metadata.name = "税务提示词手册".into();
    storage::write_new_project(&project_path, &outcome.project)?;
    let (project, _) = storage::read_project(&project_path)?;
    let exported = delivery::export_delivery(&delivery_path, &project)?;
    let report = json!({
        "sourcePath": source,
        "targetPath": project_path,
        "documentCount": project.documents.len(),
        "roundCount": project.documents.iter().map(|document| document.rounds.len()).sum::<usize>(),
        "filteredItems": outcome.filtered_items,
        "warnings": outcome.warnings,
        "contentSha256": outcome.content_sha256,
        "deliveryId": exported.delivery_id,
        "deliverySha256": exported.content_sha256,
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
