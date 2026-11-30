# 公益性捐赠税前扣除资格查询

在 Windows 上安装 Python 后，在项目目录运行：

```powershell
python -m pip install -r requirements.txt
python scripts/manage_api.py
```

浏览器打开 `http://127.0.0.1:5679`。首次使用时自动建立空的 SQLite 数据库，可录入来自主管部门公告的记录或在管理界面中批量添加。附带的两个导出脚本可将本地数据库导出成静态查询数据。

本版本发布查询界面、管理 API 和静态导出源码。数据由使用者按来源权限自行准备。
