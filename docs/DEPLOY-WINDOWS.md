# Windows 原生部署（无 Docker / 无管理员权限）

适用：Win10/11，**不能装 Docker**（系统版本低于 19044、或没有 WSL2、或账号不是管理员），但想把项目跑起来。
本方案用 micromamba（单文件、免安装、免管理员）装原生二进制，再用 pip 装 OCRmyPDF 本体。
实测环境：Win10 企业版 LTSC 1809（Build 17763）、3.9 GB 内存、普通账号，可正常完成中文 OCR 与 PDF/A 输出。

> 只要能用 Docker，优先用 [Docker 方式](DEPLOY-DOCKER.md)，省事得多。

## 0. 一条铁律：路径必须是纯 ASCII

把项目放在 **`C:\ocrpdf`** 这样的纯英文路径下（不要 `C:\用户\张三\扫描件OCR`）。
micromamba 的 libmamba 解析器遇到中文路径会**静默失败**，环境建到一半没有报错但文件缺失，排查极其痛苦。

## 1. 装 micromamba

```powershell
$root = "C:\ocrpdf"
New-Item -ItemType Directory -Force -Path $root | Out-Null
Invoke-WebRequest -Uri "https://micro.mamba.pm/api/micromamba/win-64/latest" -OutFile "$root\mamba.tar.bz2"
tar -xjf "$root\mamba.tar.bz2" -C $root    # Win10 自带 tar
# 得到 $root\Library\bin\micromamba.exe
```

## 2. 建环境（conda-forge 原生二进制）

```powershell
$mm = "$root\Library\bin\micromamba.exe"
& $mm create -y -p "$root\env" -c conda-forge python=3.11 qpdf tesseract ghostscript
```

> 注意：conda-forge **没有** `ocrmypdf` 包，别在 conda 里装它，会白等一场；OCRmyPDF 用 pip 装。

## 3. 装 OCRmyPDF 与 RapidOCR

```powershell
& "$root\env\python.exe" -m pip install --upgrade pip
& "$root\env\python.exe" -m pip install "ocrmypdf[rapidocr]" fastapi "uvicorn[standard]" python-multipart requests reportlab pikepdf pillow
```

`[rapidocr]` 这个 extra 不能省：只装 `rapidocr-onnxruntime` 满足不了 OCRmyPDF 的插件发现机制。

## 4. 中文语言包（tessdata_best）

```powershell
$td = "$root\env\share\tessdata"
New-Item -ItemType Directory -Force -Path $td | Out-Null
# 官方源：https://github.com/tesseract-ocr/tessdata_best
# 国内直连 GitHub 常失败，可用镜像（例）
Invoke-WebRequest "https://hf-mirror.com/tesseract-ocr/tessdata_best/resolve/main/chi_sim.traineddata" -OutFile "$td\chi_sim.traineddata"
Invoke-WebRequest "https://hf-mirror.com/tesseract-ocr/tessdata_best/resolve/main/eng.traineddata"     -OutFile "$td\eng.traineddata"
```

## 5. 补齐 Tesseract 配置文件（conda 版经常缺）

`ocr` 引擎会去读 `share\tessdata\configs\` 下的几个配置文件，conda 包有时没带，表现为 `read_params_file: Can't open hocr`。手工建空文件即可：

```powershell
$cfg = "$root\env\share\tessdata\configs"
New-Item -ItemType Directory -Force -Path $cfg | Out-Null
foreach ($f in "hocr","txt","pdf","tsv","alto","digits","quiet") {
  if (-not (Test-Path "$cfg\$f")) { New-Item -ItemType File -Path "$cfg\$f" | Out-Null }
}
```

## 6. 环境变量

```powershell
setx TESSDATA_PREFIX "$root\env\share\tessdata"
```

程序启动时也会自己设置 `TESSDATA_PREFIX` 与 `PATH`（`OCRUI_ENV` 指向 `C:\ocrpdf\env` 即可），所以不改系统变量也能跑。

## 7. 应用 RapidOCR 补丁（关键）

如果不关掉 `return_word_box`，字母数字串会被插空格：`FSJC-2026-0087` 变成 `F S J C - 2 0 2 6 ...`，检索必然失败。

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\fix_rapidocr_wordbox.ps1
```

脚本会改 `env\Lib\site-packages\ocrmypdf\builtin_plugins\rapidocr_ocr.py` 并留一份 `.orig` 备份。**每次重装环境后都要重跑一次。**

## 8. 启动

```powershell
$env:OCRUI_ENV  = "C:\ocrpdf\env"
$env:OCRUI_DATA = "C:\ocrpdf\data"
& "C:\ocrpdf\env\python.exe" app\app.py
# → http://127.0.0.1:8848
```

## 9. 做桌面快捷方式（可选）

新建 `WebUI.cmd`（**必须 CRLF + GBK 编码**，否则中文标题会乱码）：

```bat
@echo off
chcp 936 >nul
title 扫描件 PDF OCR 工作台
cd /d "%~dp0"
start "" http://127.0.0.1:8848
"C:\ocrpdf\env\python.exe" "%~dp0app\app.py"
```

然后给这个 `.cmd` 建快捷方式丢桌面即可，双击就启动服务并打开浏览器。

## 10. 常见坑

| 现象 | 原因 |
|---|---|
| 环境建到一半失败、无报错 | 路径含中文/空格，换成 `C:\ocrpdf` |
| `ocrmypdf: command not found` | 没用 `env\Scripts\ocrmypdf.exe`，或 `PATH` 没含 `env` |
| `read_params_file: Can't open hocr` | 第 5 步配置文件缺失 |
| 中文识别为空白 | `tessdata` 没放对位置，或 `TESSDATA_PREFIX` 指到了 `share` 而不是 `share\tessdata` |
| 输出 PDF 打开是空白页 | 缺 Ghostscript；`gswin64c --version` 检查 |
| RapidOCR 首次识别很慢 | 首次要加载 onnx 模型（约 40~80 秒），之后每页 3~6 秒 |
