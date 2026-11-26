# CHANGELOG

遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号用 `MAJOR.MINOR.PATCH`。

## [0.9.0] — 2026-11-26

首个公开版本。

### 新增
- Web 工作台（FastAPI + 原生前端）：拖拽/多选上传、并发队列、阶段进度、失败原因、重跑/删除。
- 三种识别引擎：RapidOCR（默认，中文优先）、Tesseract 5（速度优先）、PaddleOCR 官方托管 API（可选云端）。
- 不可见文本层合成：识别框 → PDF 点坐标换算，Tr 3 渲染模式叠加，画面像素零改动。
- PDF/A-2b 归档输出（Ghostscript），可切普通 PDF。
- 关键词命中率检索测试（环图 + 每词次数与页码），用于验收而非"肉眼翻页"。
- 页面预览（原图 / 结果并排、逐页翻看）、文本层全文、终端风格实时日志、深浅双主题。
- 云端引擎：官方 API 客户端（提交 → 轮询 → 下载 JSONL → 合成 → 合并），支持 PP-OCRv6 / PP-OCRv5 / PP-OCRv5-latin / PaddleOCR-VL-1.6 / 1.5 / VL / PP-StructureV3，文档解析模型输出 Markdown。
- 「API 设置」弹窗：服务地址、令牌（只回显末 4 位）、默认模型、超时、方向校正/拉平、连接测试（不耗额度）。
- Docker 单容器镜像（基于 OCRmyPDF 官方镜像 + 中文字体 + RapidOCR）、docker-compose、健康检查。
- 脚本：`make_demo_scan.py`（虚构扫描件生成）、`mock_paddle_api.py`（无令牌自测）、`check_cloud_layer.py`（像素差 + 字符框描红校验）。
- 文档：README（中/英）、Docker 部署、Windows 原生部署、云端 API、FAQ、落地页（含 JSON-LD）、`llms.txt`。

### 修复 / 已知问题
- **RapidOCR 逐字框导致编号插空格**：已通过 `docker/patch_rapidocr.py` 与 `scripts/fix_rapidocr_wordbox.ps1` 关闭 `return_word_box`（重建 Python 环境后需重跑）。
- **窄窗口滚动**：早期版本整页 `overflow:hidden` + 固定视口高度导致面板无法滚动；已改为整页滚动 + 各面板定高内部滚动 + 左栏吸顶。
- **已完成任务的运行日志为空**：列表接口只带 `log_tail`，现改为打开日志标签时拉取任务详情。
- 云端 OCR 产出为"普通 PDF + 文本层"（未过 Ghostscript 归档转换），因此不是 PDF/A-2b；需要归档请用本地引擎。
- 镜像未在作者本机运行验证（Win10 1809 装不了 Docker）。仓库自带 .github/workflows/docker.yml：启用 Actions 后每次提交都会构建镜像、起容器、跑一遍 examples/demo-contract.pdf 并断言输出字符数，用 CI 结果代替本机验证。
- 未内置登录与权限控制，公网/内网多人使用请前置 Nginx + Basic Auth。
