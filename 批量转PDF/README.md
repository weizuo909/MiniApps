# 批量转PDF

把 Excel、Word、图片批量转成 PDF，并按列表顺序一键合并。

Excel 可以勾选工作表。导出时按页宽缩放：列不会超出纸张，行多则自动分页。原文件不会被改写。

## 运行

```powershell
python -m pip install -r requirements.txt
python scripts\make_samples.py
python run.py
```

示例文件在 `samples`。

## 打包

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
```

打包结果是目录，不是单个压缩包：

`dist\批量转PDF\批量转PDF.exe`

Word / Excel 转换调用本机 Microsoft Office。没有 Office 时会依次尝试 WPS 和已安装的 LibreOffice。图片和 PDF 合并使用 Pillow、pypdf，随程序一起分发。

## 命令行

```powershell
python run.py --convert samples --out 输出 --merge
```
