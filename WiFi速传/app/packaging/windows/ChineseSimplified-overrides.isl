; SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
; SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
; Simplified Chinese overrides layered on the compiler's version-matched
; Default.isl. This keeps the installer build independent of optional Inno
; translation packs while retaining fallback strings added by future versions.

[LangOptions]
LanguageName=简体中文
LanguageID=$0804
LanguageCodePage=0
DialogFontName=Microsoft YaHei UI
DialogFontSize=9
WelcomeFontName=Microsoft YaHei UI
WelcomeFontSize=12

[Messages]
SetupAppTitle=安装
SetupWindowTitle=安装 - %1
UninstallAppTitle=卸载
UninstallAppFullTitle=%1 卸载
InformationTitle=信息
ConfirmTitle=确认
ErrorTitle=错误
SetupLdrStartupMessage=现在将安装 %1。您想要继续吗？
LdrCannotCreateTemp=无法创建临时文件。安装程序已中止
LdrCannotExecTemp=无法执行临时目录中的文件。安装程序已中止
SetupFileMissing=安装目录中缺少文件 %1。请重新下载安装包。
SetupFileCorrupt=安装文件已损坏。请重新下载安装包。
SetupFileCorruptOrWrongVer=安装文件已损坏或版本不兼容。请重新下载安装包。
InvalidParameter=无效的命令行参数：%n%n%1
SetupAlreadyRunning=安装程序已在运行。
WindowsVersionNotSupported=此程序不支持当前 Windows 版本。
OnlyOnTheseArchitectures=此程序只能安装到下列处理器架构：%n%n%1
WinVersionTooLowError=此程序需要 %1 版本 %2 或更高。
SetupAppRunningError=检测到 %1 正在运行。%n%n请先关闭程序，再点击“确定”继续。
UninstallAppRunningError=检测到 %1 正在运行。%n%n请先关闭程序，再点击“确定”继续。
ErrorCreatingDir=无法创建目录“%1”
ExitSetupTitle=退出安装程序
ExitSetupMessage=安装尚未完成。现在退出将不会安装程序。%n%n确定退出吗？
ButtonBack=< 上一步(&B)
ButtonNext=下一步(&N) >
ButtonInstall=安装(&I)
ButtonOK=确定
ButtonCancel=取消
ButtonYes=是(&Y)
ButtonNo=否(&N)
ButtonFinish=完成(&F)
ButtonBrowse=浏览(&B)...
ButtonWizardBrowse=浏览(&R)...
ClickNext=点击“下一步”继续，或点击“取消”退出安装程序。
WelcomeLabel1=欢迎使用 [name] 安装向导
WelcomeLabel2=即将在您的计算机上安装 [name/ver]。%n%n此安装不依赖 Windows Installer 服务，也不需要管理员权限。
WizardSelectDir=选择安装位置
SelectDirDesc=您想将 [name] 安装在哪里？
SelectDirLabel3=安装程序将把 [name] 安装到下面的文件夹。
SelectDirBrowseLabel=点击“下一步”继续；如需更改位置，请点击“浏览”。
DiskSpaceGBLabel=至少需要 [gb] GB 可用空间。
DiskSpaceMBLabel=至少需要 [mb] MB 可用空间。
WizardSelectTasks=选择附加任务
SelectTasksDesc=您希望安装程序执行哪些附加任务？
SelectTasksLabel2=选择附加任务，然后点击“下一步”。
WizardReady=准备安装
ReadyLabel1=安装程序已准备好安装 [name]。
ReadyLabel2a=点击“安装”开始；如需修改设置，请点击“上一步”。
ReadyLabel2b=点击“安装”开始。
ReadyMemoDir=安装位置：
ReadyMemoGroup=开始菜单文件夹：
ReadyMemoTasks=附加任务：
WizardPreparing=正在准备安装
PreparingDesc=正在准备安装 [name]。
ApplicationsFound=以下程序正在使用待更新文件。安装程序将自动关闭本定制版进程。
CloseApplications=自动关闭程序(&A)
DontCloseApplications=不要关闭程序(&D)
WizardInstalling=正在安装
InstallingLabel=正在安装 [name]，请稍候。
FinishedHeadingLabel=完成 [name] 安装向导
FinishedLabelNoIcons=[name] 已安装到您的计算机。
FinishedLabel=[name] 已安装完成，可通过快捷方式启动。
ClickFinish=点击“完成”退出安装程序。
RunEntryExec=运行 %1
SetupAborted=安装未完成。%n%n请解决问题后重新运行安装程序。
StatusClosingApplications=正在关闭程序...
StatusCreateDirs=正在创建目录...
StatusExtractFiles=正在释放文件...
StatusCreateIcons=正在创建快捷方式...
StatusCreateRegistryEntries=正在登记卸载信息...
StatusSavingUninstall=正在保存卸载信息...
StatusRunProgram=正在完成安装...
StatusRollback=正在撤销更改...
ErrorExecutingProgram=无法执行文件：%n%1
ErrorRegOpenKey=打开注册表项时出错：%n%1\%2
ErrorRegCreateKey=创建注册表项时出错：%n%1\%2
ErrorRegWriteKey=写入注册表项时出错：%n%1\%2
ConfirmUninstall=确定要移除 %1 及其所有程序文件吗？用户设置与日志将保留。
UninstallStatusLabel=正在从计算机中移除 %1，请稍候。
UninstalledAll=%1 已成功移除。
UninstalledMost=%1 已卸载，但部分文件需要手动删除。
WizardUninstalling=卸载状态
StatusUninstalling=正在卸载 %1...
ShutdownBlockReasonInstallingApp=正在安装 %1。
ShutdownBlockReasonUninstallingApp=正在卸载 %1。

[CustomMessages]
CreateDesktopIcon=创建桌面快捷方式(&D)
LaunchProgram=运行 %1
UninstallProgram=卸载 %1
