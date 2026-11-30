# WiFi速传

WiFi速传是一套面向局域网的独立文件、剪贴板与截图传输工具。项目借鉴并复用 KDE Connect 的局域网发现、配对、TLS 与跨设备通信能力，在 Windows 主开发线中加入可靠分块传输、SHA-256 校验、回执、重试、快捷键和截图发送。

## 目录结构

- `app/`：WiFi速传主开发线与发布脚本。

Windows 构建脚本会在 `%LOCALAPPDATA%\WiFiSpeedTransfer` 生成普通文件源码镜像与可重建的编译缓存，以绕开 Windows 资源编译器对中文路径和 Dropbox 文件占位属性的限制；源码、Git 历史和发布物仍以本项目为准。

## 品牌与上游关系

WiFi速传不是 KDE 官方产品，也不使用 KDE Connect 的名称或 Logo 作为产品品牌。程序用户界面、安装目录、启动器、发布包与图标均使用“WiFi速传 / WiFiSpeedTransfer”。底层仍保留必要的 KDE Connect 协议、D-Bus、进程和源码标识，以维持兼容性并履行开源许可证要求。

## 许可证

`app/` 是基于 KDE Connect 的派生开发线，继续遵循各源码文件和仓库中声明的 GPL/KDE 许可证。发布二进制时必须同时提供与精确构建提交对应的源码和许可证材料。
