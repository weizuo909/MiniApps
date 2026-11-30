use crate::model::{ExportResult, PromptBookProject};
use crate::storage::{fingerprint_bytes, write_atomic_untracked};
use chrono::Utc;
use serde_json::json;
use std::path::Path;

const DELIVERY_TEMPLATE: &str = include_str!("../../delivery-template.html");

pub fn export_delivery(path: &Path, project: &PromptBookProject) -> Result<ExportResult, String> {
    project.validate()?;
    let exported_at = Utc::now().to_rfc3339();
    // Delivery files contain templates only. Runtime values, copy history,
    // project links and variable metadata can include customer information and
    // must never cross this boundary.
    let documents: Vec<_> = project
        .documents
        .iter()
        .map(|document| {
            json!({
                "id": document.id,
                "title": document.title,
                "icon": document.icon,
                "rounds": document.rounds,
            })
        })
        .collect();
    let content_bytes =
        serde_json::to_vec(&documents).map_err(|error| format!("无法计算交付内容指纹：{error}"))?;
    let content_sha256 = fingerprint_bytes(&content_bytes);
    let delivery_id = uuid::Uuid::new_v4().to_string();
    let payload = json!({
        "projectName": project.metadata.name,
        "metadata": { "name": project.metadata.name },
        "deliveryId": delivery_id,
        "contentSha256": content_sha256,
        "exportedAt": exported_at,
        "documents": documents,
    });
    let payload_json = serde_json::to_string(&payload)
        .map_err(|error| format!("无法生成交付数据：{error}"))?
        .replace('<', "\\u003c")
        .replace('\u{2028}', "\\u2028")
        .replace('\u{2029}', "\\u2029");
    let html = DELIVERY_TEMPLATE.replace("__PAYLOAD__", &payload_json);
    write_atomic_untracked(path, html.as_bytes())?;
    Ok(ExportResult {
        path: path.to_string_lossy().to_string(),
        delivery_id,
        content_sha256,
        exported_at,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{
        runtime_for_rounds, PromptDocument, PromptRound, PromptVariable, VariableOrigin,
    };
    use serde_json::json;
    use tempfile::tempdir;

    #[test]
    fn delivery_is_standalone_and_has_no_persistence_or_dynamic_html_sink() {
        let mut project = PromptBookProject::new("安全交付".into(), Utc::now().to_rfc3339());
        let rounds = vec![PromptRound {
            id: "round".into(),
            title: "第一轮".into(),
            content: json!({"type":"doc","content":[{"type":"paragraph","content":[{"type":"text", "text":"</script><img onerror=alert(1)>"}]}]}),
        }];
        let mut runtime = runtime_for_rounds(&rounds);
        runtime
            .values
            .insert("客户名称".into(), "DELIVERY_SECRET_SENTINEL".into());
        project.documents.push(PromptDocument {
            id: "doc".into(),
            title: "题型".into(),
            icon: "📘".into(),
            rounds,
            variables: vec![PromptVariable {
                id: "variable".into(),
                name: "客户名称".into(),
                origin: VariableOrigin::Manual,
            }],
            runtime,
        });
        let dir = tempdir().unwrap();
        let path = dir.path().join("delivery.html");
        export_delivery(&path, &project).unwrap();
        let html = std::fs::read_to_string(path).unwrap();
        assert!(html.contains("Content-Security-Policy"));
        assert!(!html.contains("localStorage"));
        assert!(!html.contains("sessionStorage"));
        assert!(!html.contains("indexedDB"));
        assert!(!html.contains("innerHTML"));
        assert!(!html.contains("</script><img"));
        assert!(!html.contains("DELIVERY_SECRET_SENTINEL"));
        assert!(!html.contains("\"runtime\""));
        assert!(!html.contains("\"variables\""));
        assert!(html.contains("id=\"menu\""));
        assert!(html.contains("aria-label=\"打开题型导航\""));
        // Mobile-safe delivery UX baked into the software export template
        assert!(html.contains("isSecureContext"));
        assert!(html.contains("execCommand"));
        assert!(html.contains("plainDoc"));
        assert!(html.contains("card-toggle"));
        assert!(html.contains("prefers-color-scheme:dark"));
        assert!(html.contains("color-scheme"));
        assert!(html.contains("当前题型全部轮次已复制"));
        assert!(!html.contains(">折叠<"));
        assert!(html.contains("第一轮"));
        // Opening angle brackets in payload JSON are escaped to keep the HTML script block safe.
        assert!(html.contains(r"\u003c"));
    }
}
