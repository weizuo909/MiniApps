use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
use unicode_segmentation::UnicodeSegmentation;

pub const SCHEMA_VERSION: u32 = 8;
pub const APP_VERSION: &str = env!("CARGO_PKG_VERSION");
const BRANCH_COLORS: &[&str] = &["blue", "violet", "rose", "amber", "green", "cyan", "orange", "indigo"];

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct PromptBookProject {
    pub schema_version: u32,
    pub project_id: String,
    pub metadata: ProjectMetadata,
    pub documents: Vec<PromptDocument>,
    pub project_links: Vec<[String; 2]>,
    pub project_groups: Vec<ProjectGroup>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ProjectGroup {
    pub id: String,
    pub title: String,
    pub collapsed: bool,
    pub parent_group_id: Option<String>,
    pub color_key: BranchColorKey,
    pub document_ids: Vec<String>,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum BranchColorKey { Blue, Violet, Rose, Amber, Green, Cyan, Orange, Indigo }

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct ProjectMetadata {
    pub name: String,
    pub created_at: String,
    pub updated_at: String,
    pub revision: u64,
    pub app_version: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct PromptDocument {
    pub id: String,
    pub title: String,
    pub icon: String,
    pub rounds: Vec<PromptRound>,
    pub variables: Vec<PromptVariable>,
    pub runtime: DocumentRuntime,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PromptVariable {
    pub id: String,
    pub name: String,
    pub origin: VariableOrigin,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum VariableOrigin {
    Auto,
    Manual,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, Default)]
#[serde(rename_all = "camelCase")]
pub struct RoundRuntime {
    pub cleanup: bool,
    pub copied_at: String,
    pub last_output: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, Default)]
#[serde(rename_all = "camelCase")]
pub struct DocumentRuntime {
    pub values: HashMap<String, String>,
    pub rounds: HashMap<String, RoundRuntime>,
    pub active_round_id: String,
    pub complete: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct PromptRound {
    pub id: String,
    pub title: String,
    pub content: Value,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct OpenedProject {
    pub path: String,
    pub fingerprint: String,
    pub project: PromptBookProject,
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SaveResult {
    pub path: String,
    pub fingerprint: String,
    pub revision: u64,
    pub saved_at: String,
    pub backup_created: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct BackupInfo {
    pub path: String,
    pub file_name: String,
    pub created_at: String,
    pub size: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RecentProject {
    pub path: String,
    pub name: String,
    pub last_opened_at: String,
    pub exists: bool,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ImportReport {
    pub source_path: String,
    pub target_path: String,
    pub opened: OpenedProject,
    pub document_count: usize,
    pub round_count: usize,
    pub filtered_items: Vec<String>,
    pub warnings: Vec<String>,
    pub content_sha256: String,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ExportResult {
    pub path: String,
    pub delivery_id: String,
    pub content_sha256: String,
    pub exported_at: String,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct StartupRecoveryInfo {
    pub path: String,
    pub project_readable: bool,
    pub warnings: Vec<String>,
    pub backups: Vec<BackupInfo>,
    pub error: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct ProjectPackage {
    pub format: String,
    pub version: u32,
    pub exported_at: String,
    pub projects: Vec<PackageProject>,
    pub links: Vec<[String; 2]>,
    pub include_runtime: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct PackageProject {
    pub id: String,
    pub title: String,
    pub icon: String,
    pub rounds: Vec<PromptRound>,
    pub variables: Vec<PromptVariable>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub runtime: Option<DocumentRuntime>,
}

pub fn runtime_for_rounds(rounds: &[PromptRound]) -> DocumentRuntime {
    let rounds_runtime = rounds
        .iter()
        .map(|round| (round.id.clone(), RoundRuntime::default()))
        .collect();
    DocumentRuntime {
        values: HashMap::new(),
        rounds: rounds_runtime,
        active_round_id: rounds
            .first()
            .map(|round| round.id.clone())
            .unwrap_or_default(),
        complete: false,
    }
}

fn color_from_id(id: &str) -> &'static str {
    let mut hash: u32 = 2_166_136_261;
    for byte in id.as_bytes() { hash ^= u32::from(*byte); hash = hash.wrapping_mul(16_777_619); }
    BRANCH_COLORS[(hash as usize) % BRANCH_COLORS.len()]
}

pub fn looks_like_emoji(value: &str) -> bool {
    let value=value.trim(); if value.is_empty() || value=="◈" { return false; }
    if UnicodeSegmentation::graphemes(value,true).count()!=1 { return false; }
    value.chars().any(|ch| matches!(ch as u32, 0x00A9 | 0x00AE | 0x203C | 0x2049 | 0x2122 | 0x2139 | 0x2194..=0x2199 | 0x21A9..=0x21AA | 0x2300..=0x23FF | 0x24C2 | 0x25AA..=0x25AB | 0x25B6 | 0x25C0 | 0x25FB..=0x25FE | 0x2600..=0x27BF | 0x2934..=0x2935 | 0x2B00..=0x2BFF | 0x3030 | 0x303D | 0x3297 | 0x3299 | 0x1F000..=0x1FAFF))
        || (value.chars().count()>=2 && value.chars().all(|ch| matches!(ch as u32, 0x1F1E6..=0x1F1FF)))
        || value.contains('\u{20E3}')
}

fn migrate_legacy_value(value: &mut Value, source_version: u64) -> Result<(), String> {
    let object = value
        .as_object_mut()
        .ok_or_else(|| "项目根节点必须是对象".to_string())?;
    object.insert("schemaVersion".into(), json!(SCHEMA_VERSION));
    object
        .entry("projectLinks")
        .or_insert_with(|| Value::Array(Vec::new()));
    object
        .entry("projectGroups")
        .or_insert_with(|| Value::Array(Vec::new()));
    if source_version == 6 {
        let groups = object
            .get_mut("projectGroups")
            .and_then(Value::as_array_mut)
            .ok_or_else(|| "schema v6 项目的 projectGroups 必须是数组".to_string())?;
        for group in groups {
            let group = group
                .as_object_mut()
                .ok_or_else(|| "schema v6 分组必须是对象".to_string())?;
            group.entry("parentGroupId").or_insert(Value::Null);
        }
    }
    let documents = object.get_mut("documents").and_then(Value::as_array_mut).ok_or_else(|| format!("schema v{source_version} 项目的 documents 必须是数组"))?;
    for document in documents {
        let document = document
            .as_object_mut()
            .ok_or_else(|| format!("schema v{source_version} 项目项必须是对象"))?;
        document.remove("badge");
        let icon=document.get("icon").and_then(Value::as_str).unwrap_or_default();
        if !looks_like_emoji(icon) { document.insert("icon".into(), json!("📝")); }
        if source_version != 4 { continue; }
        document.entry("variables").or_insert_with(|| Value::Array(Vec::new()));
        let round_ids: Vec<String> = document
            .get("rounds")
            .and_then(Value::as_array)
            .ok_or_else(|| "schema v4 项目的 rounds 必须是数组".to_string())?
            .iter()
            .filter_map(|round| round.get("id").and_then(Value::as_str).map(str::to_string))
            .collect();
        let runtime = document.entry("runtime").or_insert_with(|| json!({}));
        let runtime = runtime
            .as_object_mut()
            .ok_or_else(|| "schema v4 项目的 runtime 必须是对象".to_string())?;
        runtime.entry("values").or_insert_with(|| json!({}));
        let runtime_rounds = runtime.entry("rounds").or_insert_with(|| json!({}));
        let runtime_rounds = runtime_rounds
            .as_object_mut()
            .ok_or_else(|| "schema v4 项目的 runtime.rounds 必须是对象".to_string())?;
        for round_id in &round_ids {
            runtime_rounds
                .entry(round_id.clone())
                .or_insert_with(|| json!({"cleanup":false,"copiedAt":"","lastOutput":""}));
        }
        runtime
            .entry("activeRoundId")
            .or_insert_with(|| json!(round_ids.first().cloned().unwrap_or_default()));
        runtime.entry("complete").or_insert_with(|| json!(false));
    }
    let groups=object.get_mut("projectGroups").and_then(Value::as_array_mut).ok_or_else(|| "projectGroups 必须是数组".to_string())?;
    let mut root_index=0usize;
    for group in groups {
        let group=group.as_object_mut().ok_or_else(|| "项目分组必须是对象".to_string())?;
        let is_root=group.get("parentGroupId").is_none_or(Value::is_null);
        let id=group.get("id").and_then(Value::as_str).unwrap_or_default();
        let color=if is_root { let value=BRANCH_COLORS[root_index%BRANCH_COLORS.len()];root_index+=1;value } else { color_from_id(id) };
        group.insert("colorKey".into(),json!(color));
    }
    Ok(())
}

impl PromptBookProject {
    pub fn new(name: String, now: String) -> Self {
        Self {
            schema_version: SCHEMA_VERSION,
            project_id: uuid::Uuid::new_v4().to_string(),
            metadata: ProjectMetadata {
                name,
                created_at: now.clone(),
                updated_at: now,
                revision: 1,
                app_version: APP_VERSION.to_string(),
            },
            documents: Vec::new(),
            project_links: Vec::new(),
            project_groups: Vec::new(),
        }
    }

    pub fn from_json_bytes(bytes: &[u8]) -> Result<Self, String> {
        let mut value: Value = serde_json::from_slice(bytes)
            .map_err(|error| format!("不是有效的 PromptBook JSON：{error}"))?;
        let schema_version = value
            .get("schemaVersion")
            .and_then(Value::as_u64)
            .ok_or_else(|| "项目缺少 schemaVersion".to_string())?;
        match schema_version {
            4 | 5 | 6 | 7 => migrate_legacy_value(&mut value, schema_version)?,
            version if version == u64::from(SCHEMA_VERSION) => {}
            version => {
                return Err(format!(
                    "不支持的项目版本：{version}（当前支持 schema v4/v5/v6/v7/v{SCHEMA_VERSION}）"
                ))
            }
        }
        let project: Self =
            serde_json::from_value(value).map_err(|error| format!("项目结构无效：{error}"))?;
        project.validate()?;
        Ok(project)
    }

    pub fn validate(&self) -> Result<(), String> {
        if self.schema_version != SCHEMA_VERSION {
            return Err(format!(
                "不支持的项目版本：{}（当前支持 {}）",
                self.schema_version, SCHEMA_VERSION
            ));
        }
        if self.project_id.trim().is_empty() || self.metadata.name.trim().is_empty() {
            return Err("项目标识或名称为空".into());
        }
        let mut doc_ids = HashSet::new();
        for document in &self.documents {
            if !doc_ids.insert(&document.id) {
                return Err(format!("项目标识重复：{}", document.id));
            }
            document.validate()?;
        }
        let mut links = HashSet::new();
        for [left, right] in &self.project_links {
            if left == right || !doc_ids.contains(left) || !doc_ids.contains(right) {
                return Err("projectLinks 只能连接同一工程内两个不同项目".into());
            }
            let canonical = if left < right {
                (left.as_str(), right.as_str())
            } else {
                (right.as_str(), left.as_str())
            };
            if !links.insert(canonical) {
                return Err("projectLinks 存在重复关联".into());
            }
        }
        let mut group_ids = HashSet::new();
        let mut assigned_documents = HashSet::new();
        for group in &self.project_groups {
            if group.id.trim().is_empty() || group.title.trim().is_empty() || !group_ids.insert(group.id.as_str()) {
                return Err("项目分组标识重复，或名称为空".into());
            }
            for document_id in &group.document_ids {
                if !doc_ids.contains(document_id) || !assigned_documents.insert(document_id) {
                    return Err("每个项目只能属于一个有效分组".into());
                }
            }
        }
        let parents: HashMap<&str, Option<&str>> = self.project_groups.iter().map(|group| (group.id.as_str(), group.parent_group_id.as_deref())).collect();
        for group in &self.project_groups {
            if let Some(parent) = group.parent_group_id.as_deref() {
                if !group_ids.contains(parent) {
                    return Err("分组父节点不存在".into());
                }
            }
            let mut seen = HashSet::from([group.id.as_str()]);
            let mut parent = group.parent_group_id.as_deref();
            while let Some(parent_id) = parent {
                if !seen.insert(parent_id) {
                    return Err("项目分组不能形成循环".into());
                }
                parent = parents.get(parent_id).copied().flatten();
            }
        }
        Ok(())
    }
}

impl PromptDocument {
    pub fn validate(&self) -> Result<(), String> {
        if self.id.trim().is_empty() || self.title.trim().is_empty() {
            return Err("项目标识或标题为空".into());
        }
        if !looks_like_emoji(&self.icon) { return Err(format!("项目“{}”的图标必须是 Emoji",self.title)); }
        let mut variable_ids = HashSet::new();
        let mut variable_names = HashSet::new();
        for variable in &self.variables {
            let name = variable.name.trim();
            if variable.id.trim().is_empty() || name.is_empty() {
                return Err(format!("项目“{}”存在空变量标识或名称", self.title));
            }
            if !variable_ids.insert(&variable.id) || !variable_names.insert(name) {
                return Err(format!("项目“{}”存在重复变量", self.title));
            }
        }
        let mut round_ids: HashSet<String> = HashSet::new();
        for round in &self.rounds {
            if round.id.trim().is_empty() || round.title.trim().is_empty() {
                return Err(format!("项目“{}”存在空轮次标识或标题", self.title));
            }
            if !round_ids.insert(round.id.clone()) {
                return Err(format!(
                    "项目“{}”存在重复轮次标识：{}",
                    self.title, round.id
                ));
            }
            validate_tiptap_document(&round.content)?;
        }
        if self.rounds.is_empty() {
            if !self.runtime.active_round_id.is_empty()
                || !self.runtime.rounds.is_empty()
                || self.runtime.complete
            {
                return Err(format!("项目“{}”的空轮次运行状态无效", self.title));
            }
        } else if !round_ids.contains(&self.runtime.active_round_id) {
            return Err(format!("项目“{}”的当前轮次无效", self.title));
        }
        let runtime_round_ids: HashSet<&String> = self.runtime.rounds.keys().collect();
        let round_id_refs: HashSet<&String> = round_ids.iter().collect();
        if runtime_round_ids != round_id_refs {
            return Err(format!("项目“{}”的轮次运行状态与模板不一致", self.title));
        }
        if self
            .runtime
            .values
            .keys()
            .any(|name| name.trim().is_empty())
        {
            return Err(format!("项目“{}”存在空的基本信息名称", self.title));
        }
        Ok(())
    }
}

impl ProjectPackage {
    pub fn validate(&self) -> Result<(), String> {
        if self.format != "promptbook-projects" || self.version != 2 {
            return Err("仅支持 promptbook-projects v2 项目包".into());
        }
        if self.exported_at.trim().is_empty() {
            return Err("项目包缺少 exportedAt".into());
        }
        let mut ids = HashSet::new();
        for project in &self.projects {
            if !ids.insert(&project.id) {
                return Err(format!("项目包存在重复项目标识：{}", project.id));
            }
            if self.include_runtime != project.runtime.is_some() {
                return Err("项目包的 includeRuntime 与项目内容不一致".into());
            }
            let document = PromptDocument {
                id: project.id.clone(),
                title: project.title.clone(),
                icon: project.icon.clone(),
                rounds: project.rounds.clone(),
                variables: project.variables.clone(),
                runtime: project
                    .runtime
                    .clone()
                    .unwrap_or_else(|| runtime_for_rounds(&project.rounds)),
            };
            document.validate()?;
        }
        let mut links = HashSet::new();
        for [left, right] in &self.links {
            if left == right || !ids.contains(left) || !ids.contains(right) {
                return Err("项目包关联只能连接包内两个不同项目".into());
            }
            let canonical = if left < right {
                (left.as_str(), right.as_str())
            } else {
                (right.as_str(), left.as_str())
            };
            if !links.insert(canonical) {
                return Err("项目包存在重复关联".into());
            }
        }
        Ok(())
    }
}

const ALLOWED_NODE_TYPES: &[&str] = &[
    "doc",
    "paragraph",
    "text",
    "heading",
    "bulletList",
    "orderedList",
    "listItem",
    "blockquote",
    "codeBlock",
    "hardBreak",
];
const ALLOWED_MARK_TYPES: &[&str] = &["bold", "italic", "code"];

pub fn validate_tiptap_document(value: &Value) -> Result<(), String> {
    fn walk(value: &Value, depth: usize) -> Result<(), String> {
        if depth > 64 {
            return Err("正文嵌套层级过深".into());
        }
        let object = value
            .as_object()
            .ok_or_else(|| "正文节点必须是对象".to_string())?;
        let node_type = object
            .get("type")
            .and_then(Value::as_str)
            .ok_or_else(|| "正文节点缺少 type".to_string())?;
        if !ALLOWED_NODE_TYPES.contains(&node_type) {
            return Err(format!("正文包含不允许的节点：{node_type}"));
        }
        if node_type == "heading" {
            let level = object
                .get("attrs")
                .and_then(Value::as_object)
                .and_then(|attrs| attrs.get("level"))
                .and_then(Value::as_u64)
                .unwrap_or(2);
            if !(2..=3).contains(&level) {
                return Err("正文标题只允许 H2 或 H3".into());
            }
        }
        if let Some(marks) = object.get("marks") {
            for mark in marks
                .as_array()
                .ok_or_else(|| "marks 必须是数组".to_string())?
            {
                let mark_type = mark
                    .get("type")
                    .and_then(Value::as_str)
                    .ok_or_else(|| "mark 缺少 type".to_string())?;
                if !ALLOWED_MARK_TYPES.contains(&mark_type) {
                    return Err(format!("正文包含不允许的格式：{mark_type}"));
                }
            }
        }
        if let Some(content) = object.get("content") {
            for child in content
                .as_array()
                .ok_or_else(|| "content 必须是数组".to_string())?
            {
                walk(child, depth + 1)?;
            }
        }
        Ok(())
    }

    walk(value, 0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn schema_v4_is_upgraded_with_clean_runtime_and_links() {
        let bytes = serde_json::to_vec(&json!({
            "schemaVersion": 4,
            "projectId": "engineering",
            "metadata": {
                "name": "旧工程",
                "createdAt": "2026-01-01T00:00:00Z",
                "updatedAt": "2026-01-01T00:00:00Z",
                "revision": 3,
                "appVersion": "1.0.0"
            },
            "documents": [{
                "id": "project-a",
                "title": "项目 A",
                "badge": "",
                "icon": "◈",
                "rounds": [{
                    "id": "round-a",
                    "title": "第 1 轮",
                    "content": {"type":"doc","content":[{"type":"paragraph"}]}
                }]
            }]
        }))
        .unwrap();

        let project = PromptBookProject::from_json_bytes(&bytes).unwrap();

        assert_eq!(project.schema_version, SCHEMA_VERSION);
        assert!(project.project_links.is_empty());
        assert!(project.project_groups.is_empty());
        assert!(project.documents[0].variables.is_empty());
        assert_eq!(project.documents[0].runtime.active_round_id, "round-a");
        assert!(project.documents[0].runtime.rounds.contains_key("round-a"));
        assert!(project.documents[0].runtime.values.is_empty());
        assert_eq!(project.documents[0].icon,"📝");
    }

    #[test]
    fn schema_v5_is_upgraded_but_missing_runtime_is_still_rejected() {
        let bytes = serde_json::to_vec(&json!({
            "schemaVersion": 5,
            "projectId": "engineering",
            "metadata": {
                "name": "损坏工程",
                "createdAt": "2026-01-01T00:00:00Z",
                "updatedAt": "2026-01-01T00:00:00Z",
                "revision": 1,
                "appVersion": "1.0.0"
            },
            "documents": [{
                "id": "project-a",
                "title": "项目 A",
                "badge": "",
                "icon": "◈",
                "rounds": [],
                "variables": []
            }],
            "projectLinks": []
        }))
        .unwrap();

        let error = PromptBookProject::from_json_bytes(&bytes).unwrap_err();
        assert!(error.contains("runtime"));
    }

    #[test]
    fn schema_v6_groups_are_upgraded_to_root_groups() {
        let mut value = serde_json::to_value(PromptBookProject::new(
            "旧分组工程".into(),
            "2026-01-01T00:00:00Z".into(),
        ))
        .unwrap();
        value["schemaVersion"] = json!(6);
        value["projectGroups"] = json!([{
            "id": "group-a",
            "title": "旧分组",
            "collapsed": true,
            "documentIds": []
        }]);

        let project = PromptBookProject::from_json_bytes(&serde_json::to_vec(&value).unwrap()).unwrap();

        assert_eq!(project.schema_version, SCHEMA_VERSION);
        assert_eq!(project.project_groups.len(), 1);
        assert_eq!(project.project_groups[0].parent_group_id, None);
        assert_eq!(project.project_groups[0].color_key, BranchColorKey::Blue);
        assert!(project.project_groups[0].collapsed);
    }

    #[test]
    fn schema_v7_tree_drops_badges_and_assigns_branch_colors() {
        let bytes=serde_json::to_vec(&json!({"schemaVersion":7,"projectId":"p","metadata":{"name":"v7","createdAt":"2026-01-01T00:00:00Z","updatedAt":"2026-01-01T00:00:00Z","revision":1,"appVersion":"1.0.0"},"documents":[{"id":"d","title":"旧项目","badge":"已审核","icon":"◈","rounds":[{"id":"r","title":"第 1 轮","content":{"type":"doc","content":[{"type":"paragraph"}]}}],"variables":[],"runtime":{"values":{},"rounds":{"r":{"cleanup":false,"copiedAt":"","lastOutput":""}},"activeRoundId":"r","complete":false}}],"projectLinks":[],"projectGroups":[{"id":"root","title":"根","collapsed":false,"parentGroupId":null,"documentIds":[]},{"id":"child","title":"子","collapsed":false,"parentGroupId":"root","documentIds":["d"]}]})).unwrap();
        let project=PromptBookProject::from_json_bytes(&bytes).unwrap();assert_eq!(project.schema_version,8);assert_eq!(project.documents[0].icon,"📝");assert_eq!(project.project_groups[0].color_key,BranchColorKey::Blue);assert!(!serde_json::to_value(project).unwrap()["documents"][0].as_object().unwrap().contains_key("badge"));
    }

    #[test]
    fn group_cycles_are_rejected() {
        let mut project = PromptBookProject::new(
            "循环分组工程".into(),
            "2026-01-01T00:00:00Z".into(),
        );
        project.project_groups = vec![
            ProjectGroup { id: "a".into(), title: "A".into(), collapsed: false, parent_group_id: Some("b".into()), color_key:BranchColorKey::Blue, document_ids: vec![] },
            ProjectGroup { id: "b".into(), title: "B".into(), collapsed: false, parent_group_id: Some("a".into()), color_key:BranchColorKey::Violet, document_ids: vec![] },
        ];

        assert!(project.validate().unwrap_err().contains("循环"));
    }
}
