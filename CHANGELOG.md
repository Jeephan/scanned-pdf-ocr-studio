# CHANGELOG

遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号用 `MAJOR.MINOR.PATCH`。

## [0.9.1] — 2026-11-29

### 新增
- **失败原因可读**：10 类本地错误自动归类（密码保护 / PDF 结构损坏 / 原文件被占用 / Ghostscript / PDF/A 转换 / 磁盘满 / 内存不足 / tessdata 缺失 / RapidOCR 初始化 / 参数不支持），并给出处理建议；退出码 2/3/4 有专门话术。云端错误按 `kind`（auth/rate/limit/time/net/format/api/job/font）给建议。
- **错误三字段**：任务记录新增 `error`（一句话原因）、`error_detail`（清洗后的原始报错，剔除 traceback 栈帧）、`error_hint`（建议）；`/api/status` 与任务列表同步下发。
- **一键重跑**：`POST /api/jobs/{id}/retry`（可选 `engine` / `redo`）与 `POST /api/jobs/retry-failed`（批量重排所有失败任务，可指定 `ids`）；界面提供「↻ 一键重跑失败 (N)」「改用 Tesseract 重跑」。
- **顶部数据面板**：5 张卡（任务总数 / 已完成 / **失败** / 处理页数 / 生成字符）+ 队列胶囊（全部 / 进行中 / 已完成 / 失败 / 已跳过），点卡片或胶囊即筛选，失败卡红框告警；支持 `?filter=error` / `?job=<id>` 深链。
- **失败详情横幅**：一句话原因、原始报错、建议、三个快捷操作（重跑 / 换引擎 / 看日志）。
- **并发提到 10**：`OCRUI_MAX_CONCURRENT`（默认 10）、`OCRUI_JOB_THREADS`（单任务 `-j`，默认 4）+ 内存闸门（`OCRUI_MEM_PER_JOB` 380、`OCRUI_MIN_FREE_MB` 180、`OCRUI_MEM_WAIT` 240）：内存不足时任务转「等待内存」排队而不是报错，第一个任务永远放行，避免整队列卡死。

### 修复
- **云端「任务提交队列已满（HTTP 400）」**：官方按令牌限并发，原来多个云端任务一起提交会被拒。现在云端提交自动串行（`OCRUI_API_CONCURRENT` 默认 1），并对 400/429/超时/5xx 做 5 次退避重试（30/60/90/120s），任务不再因为队列忙直接判失败。
- **云端「系统缺少可用中文字体」误报**：改为多候选（simhei/msyh/simsun/Deng/msjh + `assets/fonts/`、`data/fonts/`、`OCRUI_FONT`），失败不再永久缓存、下次自动重试，报错带上具体原因。
- **云端超 100 页自动分卷并合并**：超过官方上限（`OCRUI_API_MAX_PAGES`=100）的文档自动按 `OCRUI_API_CHUNK`（默认 90 页）切卷，逐卷提交识别，全部完成后用 pikepdf 按页码顺序合并成一个 PDF（页码连续、文本层完整），临时分卷自动清理；进度与日志按「第 k/n 卷」展示，不再直接报 limit 失败。文档解析模型（Markdown 输出）同样分卷后按页拼接。
- 新增 `scripts/split_for_cloud.py`：把超过官方 100 页上限的 PDF 按页数拆成分卷（页码连续、每卷仍是完整可搜索 PDF）。

### 改进
- `/api/status` 的引擎版本号改为 600s 缓存（原来每次轮询起 4 个子进程，满载时把面板拖慢）；新增 `queue{queued,threads}` 与 `mem{free_mb,per_job_mb,min_free_mb}`，面板显示「可用 x.x GB」。
- 服务重启时，上次处于 queued/running 的任务标记为失败并写明「服务重启，任务被中断 / 上次状态 / 进度 x% / 点重跑继续」，不再无声挂住。
- 历史失败任务在服务启动时自动补齐「原因 + 建议 + 清洗后的报错」——老记录只有退出码或英文报错（如 `PdfiumError`、`500 Internal Server Error`）也会被翻译成中文原因。
- 退出码 0 但输出文件不存在时，明确报「引擎正常退出但没有生成输出文件」。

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
