# 重新应用 RapidOCR 补丁：关闭逐字框输出
# 作用：让 OCR 文本层里的字母数字串保持连续（"FSJC-2026-0087" 而不是 "F S J C - 2 0 2 6"），
#      修复 ocrmypdf 内置 rapidocr 插件默认 return_word_box=True 造成的插空格问题。
# 何时用：重建 Python 环境（重装 ocrmypdf）之后执行一次。

$ErrorActionPreference = 'Stop'
$f = Join-Path $PSScriptRoot '..\env\Lib\site-packages\ocrmypdf\builtin_plugins\rapidocr_ocr.py'
$f = [IO.Path]::GetFullPath($f)
if (-not (Test-Path -LiteralPath $f)) { throw "找不到插件文件：$f" }

$txt = Get-Content -LiteralPath $f -Raw
if ($txt -notmatch "'Global.return_word_box': True") {
    Write-Host "已是补丁状态，无需处理。"
    return
}
if (-not (Test-Path -LiteralPath "$f.orig")) { Copy-Item -LiteralPath $f -Destination "$f.orig" -Force }
$txt = $txt.Replace("'Global.return_word_box': True,", "'Global.return_word_box': False,")
$txt = $txt.Replace("        return_word_box=rec,", "        return_word_box=False,")
Set-Content -LiteralPath $f -Value $txt -Encoding UTF8 -NoNewline
Write-Host "补丁已应用：$f"
