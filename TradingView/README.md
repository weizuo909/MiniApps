# TradingView 帮助中心研究工具

用于在本地建立和查找 TradingView 中文帮助中心的文章索引。安装 Python 后执行 `python -m pip install -r requirements.txt`。使用 `python knowledge/kb.py --help` 查看命令。首次使用搜索或生成目录前运行 `python knowledge/kb.py refresh`。

`report.py` 根据本地生成的 `knowledge/catalog.json` 及自行编写的 `knowledge/study-notes.json` 生成报告。后者需要 `reviewed_on` 日期以及按文章 ID 索引的 `notes` 对象。
