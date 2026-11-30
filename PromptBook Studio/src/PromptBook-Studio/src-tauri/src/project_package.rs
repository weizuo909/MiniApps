use crate::model::{looks_like_emoji, ProjectPackage};
use crate::storage::write_atomic_untracked;
use serde_json::{json, Value};
use std::ffi::OsStr;
use std::fs;
use std::path::Path;

const MAX_PACKAGE_BYTES: u64 = 32 * 1024 * 1024;

fn ensure_json_extension(path: &Path) -> Result<(), String> {
    let is_json = path
        .extension()
        .and_then(OsStr::to_str)
        .map(|extension| extension.eq_ignore_ascii_case("json"))
        .unwrap_or(false);
    if !is_json {
        return Err("项目包必须使用 .json 扩展名".into());
    }
    Ok(())
}

pub fn write(path: &Path, package: &ProjectPackage) -> Result<(), String> {
    ensure_json_extension(path)?;
    package.validate()?;
    let mut bytes =
        serde_json::to_vec_pretty(package).map_err(|error| format!("无法序列化项目包：{error}"))?;
    if bytes.len() as u64 > MAX_PACKAGE_BYTES {
        return Err("项目包超过 32 MiB 限制".into());
    }
    bytes.push(b'\n');
    let reparsed: ProjectPackage =
        serde_json::from_slice(&bytes).map_err(|error| format!("项目包写入前复核失败：{error}"))?;
    reparsed.validate()?;
    write_atomic_untracked(path, &bytes)
}

pub fn read(path: &Path) -> Result<ProjectPackage, String> {
    ensure_json_extension(path)?;
    let metadata = fs::metadata(path).map_err(|error| format!("无法读取项目包属性：{error}"))?;
    if !metadata.is_file() {
        return Err("项目包路径不是文件".into());
    }
    if metadata.len() > MAX_PACKAGE_BYTES {
        return Err("项目包超过 32 MiB 限制".into());
    }
    let bytes = fs::read(path).map_err(|error| format!("无法读取项目包：{error}"))?;
    let mut value:Value=serde_json::from_slice(&bytes).map_err(|error| format!("项目包不是有效 JSON：{error}"))?;
    let version=value.get("version").and_then(Value::as_u64).ok_or_else(||"项目包缺少版本".to_string())?;
    if version==1 {
        value["version"]=json!(2);
        let projects=value.get_mut("projects").and_then(Value::as_array_mut).ok_or_else(||"项目包 projects 必须是数组".to_string())?;
        for project in projects { let project=project.as_object_mut().ok_or_else(||"项目包项目必须是对象".to_string())?;project.remove("badge");let icon=project.get("icon").and_then(Value::as_str).unwrap_or_default();if !looks_like_emoji(icon){project.insert("icon".into(),json!("📝"));} }
    } else if version!=2 { return Err(format!("仅支持 promptbook-projects v1/v2 项目包，收到 v{version}")); }
    let package: ProjectPackage =serde_json::from_value(value).map_err(|error| format!("项目包结构无效：{error}"))?;
    package.validate()?;
    Ok(package)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{PackageProject, PromptRound, PromptVariable, VariableOrigin};
    use serde_json::json;
    use tempfile::tempdir;

    fn package() -> ProjectPackage {
        ProjectPackage {
            format: "promptbook-projects".into(),
            version: 2,
            exported_at: "2026-08-25T00:00:00Z".into(),
            projects: vec![PackageProject {
                id: "project-a".into(),
                title: "项目 A".into(),
                icon: "📝".into(),
                rounds: vec![PromptRound {
                    id: "round-a".into(),
                    title: "第 1 轮".into(),
                    content: json!({"type":"doc","content":[{"type":"paragraph"}]}),
                }],
                variables: vec![PromptVariable {
                    id: "variable-a".into(),
                    name: "客户名称".into(),
                    origin: VariableOrigin::Manual,
                }],
                runtime: None,
            }],
            links: Vec::new(),
            include_runtime: false,
        }
    }

    #[test]
    fn project_package_round_trips_atomically() {
        let directory = tempdir().unwrap();
        let path = directory.path().join("项目包.json");
        let package = package();
        write(&path, &package).unwrap();
        assert_eq!(read(&path).unwrap(), package);
    }

    #[test]
    fn package_rejects_links_outside_the_exported_selection() {
        let mut package = package();
        package.links.push(["project-a".into(), "missing".into()]);
        assert!(package.validate().is_err());
    }

    #[test]
    fn v1_package_is_migrated_without_badge() {
        let directory=tempdir().unwrap();let path=directory.path().join("旧项目包.json");
        let legacy=json!({"format":"promptbook-projects","version":1,"exportedAt":"2026-08-25T00:00:00Z","projects":[{"id":"old","title":"旧项目","badge":"v1","icon":"◈","rounds":[{"id":"r","title":"第 1 轮","content":{"type":"doc","content":[{"type":"paragraph"}]}}],"variables":[]}],"links":[],"includeRuntime":false});
        fs::write(&path,serde_json::to_vec(&legacy).unwrap()).unwrap();let migrated=read(&path).unwrap();assert_eq!(migrated.version,2);assert_eq!(migrated.projects[0].icon,"📝");assert!(!serde_json::to_value(migrated).unwrap()["projects"][0].as_object().unwrap().contains_key("badge"));
    }
}
