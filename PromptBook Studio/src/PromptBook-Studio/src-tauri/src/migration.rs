use crate::model::{
    looks_like_emoji, runtime_for_rounds, ProjectMetadata, PromptBookProject, PromptDocument, PromptRound,
    APP_VERSION, SCHEMA_VERSION,
};
use crate::storage::fingerprint_bytes;
use chrono::Utc;
use regex::{Captures, Regex};
use scraper::{Html, Selector};
use serde::Deserialize;
use serde_json::{json, Value};
use std::fs;
use std::path::Path;

const FORBIDDEN_MODULE: &str = "90分以上顶级高分提示词合集";

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
struct LegacyPayload {
    schema_version: u32,
    docs: serde_json::Map<String, Value>,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
struct LegacyDocument {
    #[serde(default)]
    preamble_html: String,
    #[serde(default)]
    rounds: Vec<LegacyRound>,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
struct LegacyRound {
    #[serde(default)]
    title_html: String,
    #[serde(default)]
    body_html: String,
}

#[derive(Debug)]
pub struct MigrationOutcome {
    pub project: PromptBookProject,
    pub filtered_items: Vec<String>,
    pub warnings: Vec<String>,
    pub content_sha256: String,
}

pub fn import_html(path: &Path) -> Result<MigrationOutcome, String> {
    let html = fs::read_to_string(path).map_err(|error| format!("无法读取旧版 HTML：{error}"))?;
    let document = Html::parse_document(&html);
    let mut filtered_items = detect_unsafe_items(&html);
    let mut warnings = Vec::new();

    let project = match extract_portable_payload(&document) {
        Some(payload) => migrate_portable(payload, &document, path, &mut warnings)?,
        None => {
            warnings.push("未找到 schema v3 portable-edits-data，已按只读页面结构导入".into());
            migrate_read_only(&document, path)?
        }
    };

    if project.documents.is_empty() {
        return Err("旧版 HTML 中没有可可靠识别的题型，已停止导入且未修改源文件".into());
    }
    project.validate()?;
    filtered_items.sort();
    filtered_items.dedup();
    let canonical =
        serde_json::to_vec(&project).map_err(|error| format!("无法校验迁移结果：{error}"))?;
    Ok(MigrationOutcome {
        project,
        filtered_items,
        warnings,
        content_sha256: fingerprint_bytes(&canonical),
    })
}

fn extract_portable_payload(document: &Html) -> Option<LegacyPayload> {
    let selector = Selector::parse("script#portable-edits-data[type='application/json']").ok()?;
    let text = document.select(&selector).next()?.inner_html();
    let payload: LegacyPayload = serde_json::from_str(&text).ok()?;
    (payload.schema_version == 3).then_some(payload)
}

fn migrate_portable(
    payload: LegacyPayload,
    document: &Html,
    source_path: &Path,
    warnings: &mut Vec<String>,
) -> Result<PromptBookProject, String> {
    let metadata = extract_sidebar_metadata(document);
    if metadata.len() != payload.docs.len() {
        warnings.push(format!(
            "题型元数据数量（{}）与 portable 数据数量（{}）不同，缺失项使用键名补齐",
            metadata.len(),
            payload.docs.len()
        ));
    }

    let now = Utc::now().to_rfc3339();
    let mut documents = Vec::new();
    for (index, (key, value)) in payload.docs.into_iter().enumerate() {
        let legacy: LegacyDocument = serde_json::from_value(value)
            .map_err(|error| format!("题型 {key} 的 portable 数据无效：{error}"))?;
        let (raw_title, _badge) = metadata
            .get(index)
            .cloned()
            .unwrap_or_else(|| (key.replace('_', " "), String::new()));
        if raw_title.contains(FORBIDDEN_MODULE) {
            warnings.push(format!("已按要求跳过旧模块：{raw_title}"));
            continue;
        }
        if !legacy.preamble_html.trim().is_empty() {
            warnings.push(format!(
                "题型“{}”的旧版概览标题未重复写入轮次正文",
                raw_title
            ));
        }
        let (icon, title) = split_icon_title(&raw_title);
        let rounds: Vec<PromptRound> = legacy
            .rounds
            .into_iter()
            .enumerate()
            .map(|(round_index, round)| PromptRound {
                id: uuid::Uuid::new_v4().to_string(),
                title: plain_text(&round.title_html)
                    .trim()
                    .to_string()
                    .if_empty(format!("第 {} 轮", round_index + 1)),
                content: html_to_tiptap(&round.body_html),
            })
            .collect();
        let runtime = runtime_for_rounds(&rounds);
        documents.push(PromptDocument {
            id: uuid::Uuid::new_v4().to_string(),
            title,
            icon,
            rounds,
            variables: Vec::new(),
            runtime,
        });
    }

    Ok(PromptBookProject {
        schema_version: SCHEMA_VERSION,
        project_id: uuid::Uuid::new_v4().to_string(),
        metadata: ProjectMetadata {
            name: project_name_from_path(source_path),
            created_at: now.clone(),
            updated_at: now,
            revision: 1,
            app_version: APP_VERSION.into(),
        },
        documents,
        project_links: Vec::new(),
        project_groups: Vec::new(),
    })
}

fn migrate_read_only(document: &Html, source_path: &Path) -> Result<PromptBookProject, String> {
    let section_selector = Selector::parse(".document-section").unwrap();
    let title_selector = Selector::parse(".section-title").unwrap();
    let round_selector = Selector::parse(".round-card").unwrap();
    let summary_selector = Selector::parse("summary").unwrap();
    let body_selector = Selector::parse(".round-body").unwrap();
    let mut documents = Vec::new();

    for section in document.select(&section_selector) {
        let raw_title = section
            .select(&title_selector)
            .next()
            .map(|item| item.text().collect::<String>())
            .unwrap_or_else(|| "未命名题型".into());
        if raw_title.contains(FORBIDDEN_MODULE) {
            continue;
        }
        let (icon, title) = split_icon_title(&raw_title);
        let rounds: Vec<PromptRound> = section
            .select(&round_selector)
            .enumerate()
            .map(|(index, card)| {
                let title = card
                    .select(&summary_selector)
                    .next()
                    .map(|item| {
                        item.text()
                            .collect::<String>()
                            .replace('⌄', "")
                            .trim()
                            .to_string()
                    })
                    .unwrap_or_else(|| format!("第 {} 轮", index + 1));
                let body_html = card
                    .select(&body_selector)
                    .next()
                    .map(|item| item.inner_html())
                    .unwrap_or_default();
                PromptRound {
                    id: uuid::Uuid::new_v4().to_string(),
                    title,
                    content: html_to_tiptap(&body_html),
                }
            })
            .collect();
        let runtime = runtime_for_rounds(&rounds);
        documents.push(PromptDocument {
            id: uuid::Uuid::new_v4().to_string(),
            title,
            icon,
            rounds,
            variables: Vec::new(),
            runtime,
        });
    }

    let now = Utc::now().to_rfc3339();
    Ok(PromptBookProject {
        schema_version: SCHEMA_VERSION,
        project_id: uuid::Uuid::new_v4().to_string(),
        metadata: ProjectMetadata {
            name: project_name_from_path(source_path),
            created_at: now.clone(),
            updated_at: now,
            revision: 1,
            app_version: APP_VERSION.into(),
        },
        documents,
        project_links: Vec::new(),
        project_groups: Vec::new(),
    })
}

fn extract_sidebar_metadata(document: &Html) -> Vec<(String, String)> {
    let item_selector = Selector::parse("#fileList .file-item").unwrap();
    let title_selector = Selector::parse(":scope > div").unwrap();
    let badge_selector = Selector::parse(".badge").unwrap();
    document
        .select(&item_selector)
        .map(|item| {
            let title = item
                .select(&title_selector)
                .next()
                .map(|node| node.text().collect::<String>().trim().to_string())
                .unwrap_or_else(|| item.text().collect::<String>().trim().to_string());
            let badge = item
                .select(&badge_selector)
                .next()
                .map(|node| node.text().collect::<String>().trim().to_string())
                .unwrap_or_default();
            (title, badge)
        })
        .collect()
}

fn project_name_from_path(path: &Path) -> String {
    path.file_stem()
        .and_then(|value| value.to_str())
        .unwrap_or("导入的提示词项目")
        .replace("_本机隔离编辑器_请勿直接发送", "")
        .replace("_可直接发送只读版", "")
}

fn split_icon_title(value: &str) -> (String, String) {
    let trimmed = value.trim();
    let mut chars = trimmed.chars();
    if let Some(first) = chars.next() {
        if looks_like_emoji(&first.to_string()) {
            return (first.to_string(), chars.as_str().trim().to_string());
        }
    }
    ("📝".into(), trimmed.to_string())
}

fn detect_unsafe_items(html: &str) -> Vec<String> {
    let regex =
        Regex::new(r"(?is)<\s*(script|iframe|object|embed|form)\b|\son[a-z]+\s*=|javascript\s*:")
            .unwrap();
    regex
        .captures_iter(html)
        .filter_map(|capture| {
            capture
                .get(0)
                .map(|value| value.as_str().trim().to_lowercase())
        })
        .collect()
}

fn html_to_tiptap(html: &str) -> Value {
    let forbidden = Regex::new(
        r"(?is)<\s*(?:script|iframe|object|embed|form)\b[^>]*>.*?<\s*/\s*(?:script|iframe|object|embed|form)\s*>",
    )
    .unwrap();
    // Some schema-v3 exports stored the whole editable fragment one
    // entity-escaped layer deep inside JSON. Decode only when the fragment has
    // no real block markup yet; otherwise entities inside code blocks (such as
    // &lt;x&gt;) must remain text until that block is extracted.
    let has_real_markup = Regex::new(r"(?is)<\s*(?:p|div|br|pre|h[1-6]|ul|ol|li|blockquote)\b")
        .unwrap()
        .is_match(html);
    let decoded = if has_real_markup {
        html.to_string()
    } else {
        html_escape::decode_html_entities(html).to_string()
    };
    let mut safe = forbidden.replace_all(&decoded, "").to_string();
    let pre_regex = Regex::new(r"(?is)<pre\b[^>]*>(.*?)</pre\s*>").unwrap();
    let mut code_blocks = Vec::new();
    safe = pre_regex
        .replace_all(&safe, |captures: &Captures| {
            let code = plain_text(
                captures
                    .get(1)
                    .map(|value| value.as_str())
                    .unwrap_or_default(),
            );
            let index = code_blocks.len();
            code_blocks.push(code);
            format!("\n\nPROMPTBOOK_CODE_BLOCK_{index}\n\n")
        })
        .to_string();
    let break_regex = Regex::new(r"(?is)<br\s*/?>").unwrap();
    safe = break_regex.replace_all(&safe, "\n").to_string();
    let block_end = Regex::new(r"(?is)</\s*(p|div|h[1-6]|li|blockquote)\s*>").unwrap();
    safe = block_end.replace_all(&safe, "\n\n").to_string();
    let stripped = plain_text(&safe);
    let placeholder = Regex::new(r"^PROMPTBOOK_CODE_BLOCK_(\d+)$").unwrap();
    let mut content = Vec::new();
    for segment in stripped
        .split("\n\n")
        .map(str::trim)
        .filter(|value| !value.is_empty())
    {
        if let Some(capture) = placeholder.captures(segment) {
            let index = capture[1].parse::<usize>().unwrap_or(usize::MAX);
            let text = code_blocks.get(index).cloned().unwrap_or_default();
            content.push(json!({"type":"codeBlock","content":[{"type":"text","text":text}]}));
        } else {
            content.push(paragraph_node(segment));
        }
    }
    if content.is_empty() {
        content.push(json!({"type":"paragraph"}));
    }
    json!({"type":"doc","content":content})
}

fn paragraph_node(text: &str) -> Value {
    let mut content = Vec::new();
    for (index, line) in text.lines().enumerate() {
        if index > 0 {
            content.push(json!({"type":"hardBreak"}));
        }
        if !line.is_empty() {
            content.push(json!({"type":"text","text":line}));
        }
    }
    if content.is_empty() {
        json!({"type":"paragraph"})
    } else {
        json!({"type":"paragraph","content":content})
    }
}

fn plain_text(html: &str) -> String {
    let tag_regex = Regex::new(r"(?is)<[^>]+>").unwrap();
    let no_tags = tag_regex.replace_all(html, "");
    html_escape::decode_html_entities(&no_tags).to_string()
}

trait StringFallback {
    fn if_empty(self, fallback: String) -> String;
}

impl StringFallback for String {
    fn if_empty(self, fallback: String) -> String {
        if self.trim().is_empty() {
            fallback
        } else {
            self
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use tempfile::tempdir;

    #[test]
    fn malicious_html_becomes_safe_json() {
        let json = html_to_tiptap("<p onclick=\"alert(1)\">安全</p><script>alert(1)</script><pre><code>&lt;x&gt;</code></pre>");
        let serialized = serde_json::to_string(&json).unwrap();
        assert!(serialized.contains("安全"));
        assert!(serialized.contains("<x>"));
        assert!(!serialized.contains("onclick"));
        assert!(!serialized.contains("alert"));
        crate::model::validate_tiptap_document(&json).unwrap();
    }

    #[test]
    fn entity_escaped_legacy_markup_is_converted_to_structure() {
        let json = html_to_tiptap("&lt;p&gt;第一行&lt;br&gt;第二行&lt;/p&gt;");
        let serialized = serde_json::to_string(&json).unwrap();
        assert!(serialized.contains("第一行"));
        assert!(serialized.contains("hardBreak"));
        assert!(!serialized.contains("<p>"));
        assert!(!serialized.contains("<br>"));
        crate::model::validate_tiptap_document(&json).unwrap();
    }

    #[test]
    fn imports_schema_v3_without_forbidden_module() {
        let dir = tempdir().unwrap();
        let path = dir.path().join("legacy.html");
        fs::write(&path, r#"<!doctype html><ul id="fileList"><li class="file-item"><div>🏆 题型一</div><span class="badge">v1</span></li></ul><script id="portable-edits-data" type="application/json">{"schemaVersion":3,"docs":{"doc1":{"preambleHtml":"<h1>x</h1>","rounds":[{"titleHtml":"第一轮","bodyHtml":"<p>正文</p>"}]}}}</script>"#).unwrap();
        let outcome = import_html(&path).unwrap();
        assert_eq!(outcome.project.documents.len(), 1);
        assert_eq!(outcome.project.documents[0].rounds.len(), 1);
        assert!(!serde_json::to_string(&outcome.project)
            .unwrap()
            .contains(FORBIDDEN_MODULE));
    }

    #[test]
    fn imports_the_workspace_schema_v3_fixture_completely_when_present() {
        let manifest = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
        let source = manifest
            .parent()
            .and_then(std::path::Path::parent)
            .unwrap()
            .join("90+高分税务提示词手册_本机隔离编辑器_请勿直接发送.html");
        if !source.exists() {
            return;
        }
        let outcome = import_html(&source).unwrap();
        assert_eq!(outcome.project.documents.len(), 3);
        assert_eq!(
            outcome
                .project
                .documents
                .iter()
                .map(|document| document.rounds.len())
                .sum::<usize>(),
            21
        );
        assert!(!serde_json::to_string(&outcome.project)
            .unwrap()
            .contains(FORBIDDEN_MODULE));
    }
}
