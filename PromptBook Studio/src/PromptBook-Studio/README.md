# PromptBook Studio

PromptBook Studio 是一个 Windows 本地提示词编辑器。每个版本保存在独立的 `.promptbook` 文件中；正文不会写入浏览器缓存，也不会与其他项目共享状态。

## 核心能力

- 独立项目：新建、打开、自动保存、另存为新版本。
- 完整编辑：题型和轮次均可新增、重命名、复制、删除、排序。
- 安全存储：应用数据目录独占锁、磁盘指纹冲突检查、同目录临时文件、Windows 原子替换、3 份隐藏滚动备份；项目目录正常只保留一个 `.promptbook` 文件。
- 旧版迁移：导入 schema v3 可编辑 HTML 或可识别的只读 HTML，源文件只读不改。
- 独立交付：生成单文件 HTML，支持手机友好复制（含当前题型全部轮次）、点击标题折叠、系统亮/暗色自适应、全部展开/折叠与打印；不包含编辑或存储 API。

旧的“90分以上顶级高分提示词合集”模块不会进入编辑项目或交付 HTML。

## 项目结构

- `src/`：K3 生成并经双视口 QA 的 React/TypeScript 前端。
- `src-tauri/src/storage.rs`：项目锁、原子保存、备份、冲突检测和最近项目元数据。
- `src-tauri/src/migration.rs`：旧 HTML 到 schema v4/Tiptap JSON 的安全迁移。
- `src-tauri/src/delivery.rs`：完全独立的只读交付 HTML 生成器。
- `src-tauri/examples/generate_samples.rs`：从旧 HTML 生成示例项目、交付版和导入报告。

## 开发与验证

```powershell
npm install
npm test
npm run build
npm run test:e2e
npm run tauri build
```

Rust 单元测试：

```powershell
cargo test --manifest-path .\src-tauri\Cargo.toml
```

应用不使用 `localStorage`、`sessionStorage` 或 IndexedDB 保存项目正文。最近项目列表只包含文件路径、名称和最后打开时间。
