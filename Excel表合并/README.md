# Excel字段合并

把不同工作簿、不同工作表里的数据，按字段勾选后合并成一份新的 Excel。原文件只读，结果另存。

## 能做什么

- 添加多个 `.xlsx` / `.xlsm` / `.csv`，勾选其中任意工作表
- **纵向追加**：按字段名对齐后往下叠行（`商品` 和 `品名` 会自动对上）
- **横向关联**：勾选关键字段后按 left / inner / outer 关联
- 可改每个来源表的列映射，可只导出勾选字段
- 默认同表写出“来源文件”“来源工作表”，方便追查
- 带程序 logo，任务栏和 exe 使用同一图标

## 怎么用

1. 打开 `dist\Excel字段合并.exe`
2. 添加文件或把表格拖进窗口，勾选要合并的工作表
3. 点 **识别字段**，核对输出字段和映射
4. 纵向追加直接开始；横向关联再勾选关键字段
5. 先 **预览合并**，确认后 **开始合并**

旧版 `.xls` 请先在 Excel 里另存为 `.xlsx`。

## 从源码运行

```powershell
python -m pip install -r requirements.txt
python -m app.main
```

打包：

```powershell
powershell -File scripts\build_exe.ps1
```
