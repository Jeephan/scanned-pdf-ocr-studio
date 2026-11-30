# 扫描件 PDF OCR 工作台 · Scanned-PDF OCR Studio

> 把**扫描版 PDF（图片型）一键变成可搜索、可复制、可归档的双层 PDF**：页面像素零改动，只在上面叠一层不可见文字。
> 自带精美 Web 界面、拖拽上传、进度可视化、文本层校验与关键词命中率检索测试；可 Docker 一条命令自托管，也可纯本地离线运行，不依赖任何云服务。

[![License: MIT](https://img.shields.io/badge/license-MIT-3b5bff.svg)](LICENSE)
[![Docker](https://img.shields.io/badge/docker-ready-2496ED.svg)](#-快速开始docker推荐)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](https://www.python.org/)
[![OCRmyPDF](https://img.shields.io/badge/OCRmyPDF-17.x-2dd4bf.svg)](https://ocrmypdf.readthedocs.io/)
[![No Cloud Required](https://img.shields.io/badge/offline-by%20default-34d399.svg)](#-三种识别引擎)

**关键词**：扫描件PDF · OCR · 可搜索PDF · searchable PDF · 双层PDF · 文本层 · OCRmyPDF · Tesseract · RapidOCR · PaddleOCR · 中文OCR · PDF/A-2b · 文档数字化 · self-hosted OCR · Docker Web UI

![概览](assets/screenshots/01-overview.png)

---

## 这是什么

公司合同、发票、扫描证明、旧档案——打印→盖章→扫描之后，PDF 里只剩一张张图片：搜不到、复制不了、选不中，OCR 出来又常常把版面搞乱或者把编号读成 `F S J C - 2 0 2 6`。

这个项目做三件事，就围绕一个目标：**让扫描件恢复成"能用的电子文档"，同时一个像素都不动原图**。

1. **识别**：RapidOCR（默认，中英混排最稳）/ Tesseract / PaddleOCR 官方 API 三种引擎可选；
2. **叠层**：把识别结果写成**不可见文本层（PDF 文本渲染模式 3）**，按字符框精确贴在原图文字位置上——画面不变，但可搜索、可复制、可高亮；
3. **归档**：输出 **PDF/A-2b** 长库存档格式（本地引擎经 Ghostscript 转换），十年后还能打开。

配套一个 Web 工作台：拖拽上传、多任务并发、阶段进度、原图/结果并排预览、文本层直读、关键词命中率检索测试、终端日志，深浅双主题。

| 页面预览（原图 / 结果并排，逐页翻看） | 文本层（识别全文 + 字符统计） |
|---|---|
| ![预览](assets/screenshots/02-page-preview.png) | ![文本](assets/screenshots/03-text-layer.png) |

| 云端引擎设置（令牌自填，留空即纯离线） |
|---|
| ![API 设置](assets/screenshots/04-cloud-api-settings.png) |

---

## 为什么不用现成方案

| 方案 | 问题 |
|---|---|
| Adobe Acrobat「识别文本」 | 收费、批量差、中文错字多，不能自托管 |
| 纯命令行 OCRmyPDF | 好用，但没界面、没进度、没法验证"到底识别对了没有" |
| 商业云 OCR（百度/腾讯/阿里通用 OCR） | 按页计费、要上传原件，合同类文件不敢传 |
| 各类"PDF 转换"网页 | 上传到别人服务器、限制页数、输出常带水印或重排版面 |
| **本项目** | 本地引擎完全离线、开源可审计、Docker 自托管、输出 PDF/A 可归档，云端引擎只作为**可选**加分项 |

---

## 功能特性

- **双引擎离线识别**：RapidOCR（PP-OCR 系列模型，中文优先）+ Tesseract 5（速度优先），全部本地推理，**不联网、不上传**
- **页面零改动**：实测两页样本平均像素差 0.06/255，差异 >16 的像素仅 0.03%~0.04%
- **PDF/A-2b 归档输出**：Ghostscript 转换，可用 `verapdf` / Acrobat 校验；也可选普通 PDF
- **不可见文本层**：Tr 3 渲染模式，覆盖在原图上但不影响观感；字符框按识别框逐字定位
- **Web 工作台**：拖拽 / 多选上传、并发队列（默认 10 个任务，按可用内存自动节制）、实时阶段进度
- **失败看得懂**：失败任务不再只有退出码——自动归类成一句话原因（如"PDF 文件结构损坏""原文件被其他程序占用""内存不足"）+ 处理建议 + 原始报错，并可直接「改用另一引擎重跑」
- **一键重跑**：单个任务重跑、失败任务批量重跑（`POST /api/jobs/retry-failed`），失败任务支持换引擎 / 强制重做文本层
- **顶部数据面板**：任务总数 / 已完成 / **失败** / 处理页数 / 生成字符，点卡片或胶囊即筛选（`?filter=error` 深链可分享）
- **自带验收工具**：关键词检索命中率（环图 + 每词命中次数 + 所在页码），比肉眼翻页可靠
- **三种引擎可切换**：RapidOCR / Tesseract / **PaddleOCR 官方托管 API**（PP-OCRv6、PaddleOCR-VL-1.6 等最新模型，无需本地部署）
- **可选云端**：令牌填在界面「API 设置」里，仅存本机 `data/config.json`；**留空即完全不联网**
- **单容器 Docker**：`docker compose up -d` 即可，数据卷挂载 `./data`，重启不丢任务
- **零前端依赖**：原生 HTML/CSS/JS，无 CDN、无构建步骤，内网可用；深浅双主题
- **无人值守 CLI**：`ocrmypdf` / 批处理脚本对文件夹递归处理

---

## 快速开始（Docker，推荐）

```bash
git clone https://github.com/Jeephan/scanned-pdf-ocr-studio.git
cd scanned-pdf-ocr-studio
docker compose up -d --build
# 打开 http://localhost:8848
```

数据（任务记录、上传件、输出 PDF、`config.json`）都在 `./data`，删容器不丢东西。

不用 compose 也可以：

```bash
docker build -t ocr-studio .
docker run -d --name ocr-studio -p 8848:8848 -v "$PWD/data:/data" ocr-studio
```

镜像基于 [OCRmyPDF 官方镜像](https://hub.docker.com/r/jbarlow83/ocrmypdf)，额外装了 `chi_sim` 语言包、文泉驿中文字体（合成文本层用）和 RapidOCR。
⚠️ 首次构建约下载 1.5~2 GB；内存建议 ≥ 2 GB（每页 OCR 峰值约 200~400 MB）。

> 没有 Docker？见 [Windows 原生部署](docs/DEPLOY-WINDOWS.md)（免管理员、免 WSL，micromamba + pip 纯二进制方案，实测 Win10 1809 LTSC / 3.9 GB 内存可用）。

---

## 手动运行（已有 Python 环境）

前置：系统里要有 `ocrmypdf`、`tesseract`（含 `chi_sim` 语言包）、`ghostscript`、`qpdf`。

```bash
python -m pip install -r requirements.txt
python -m pip install "ocrmypdf[rapidocr]"      # 需要 RapidOCR 引擎时
python app/app.py                                # → http://127.0.0.1:8848
```

| 环境变量 | 默认 | 说明 |
|---|---|---|
| `OCRUI_PORT` | `8848` | 监听端口 |
| `OCRUI_DATA` | `<仓库>/data` | 任务、上传、输出、`config.json` 都放这里 |
| `OCRUI_ROOT` | 仓库根目录 | 安装根路径 |
| `OCRUI_ENV` | `<root>/env` | 可选：conda/micromamba 环境前缀，会前置到 `PATH` |
| `OCRUI_USER_WORDS` | `<data>/user_words.txt` | Tesseract 自定义词表 |
| `OCRUI_MAX_CONCURRENT` | `10` | 队列同时运行的任务数上限 |
| `OCRUI_JOB_THREADS` | `4` | 单任务 OCR 线程数（`-j`）上限 |
| `OCRUI_MEM_PER_JOB` | `380` | 每个任务预估内存（MB），用于并发闸门 |
| `OCRUI_MIN_FREE_MB` | `180` | 保留空闲内存（MB），低于此值新任务转「等待内存」 |
| `OCRUI_MEM_WAIT` | `240` | 等内存最长秒数，超时则强行开始并记日志 |
| `OCRUI_API_CONCURRENT` | `1` | 同时向 PaddleOCR 官方 API 提交的任务数（官方按令牌限并发，>1 常被判「队列已满」） |
| `OCRUI_API_RETRY_WAIT` | `30` | 被「提交队列已满（HTTP 400）」拒绝后的首次退避秒数，重试 5 次（30/60/90/120s） |
| `OCRUI_FONT` | 空 | 指定写文本层用的中文字体（`.ttf/.otf/.ttc`），不设则自动用系统 simhei/msyh/simsun 或 `assets/fonts/`、`data/fonts/` 里的字体 |
| `OCRUI_API_MAX_PAGES` | `100` | 云端单文档页数上限，超过就自动分卷（官方硬限制，别调大） |
| `OCRUI_API_CHUNK` | `90` | 自动分卷时每卷页数（留 10 页余量），识别完按页码顺序合并回一个 PDF |

**并发与内存**：上限设 10，但真正同时跑几个由可用内存决定——机械盘 + 8 GB 以下的机器通常稳定跑 2~3 个，32 GB 机器能跑满 10。内存吃紧时任务不会失败，而是显示「等待内存（可用 x MB / 需 380 MB）」排队，前一个任务结束后自动接上。小内存机器可把 `OCRUI_MEM_PER_JOB` 调低（实测 4 GB 机器用 `120` 能同时跑 4 个单页任务）。

---

## 三种识别引擎怎么选

| 引擎 | 位置 | 适合 | 产出 | 速度（2 页样例，本机 3.9GB 内存） |
|---|---|---|---|---|
| **RapidOCR**（默认） | 本地 | 中文合同、编号、金额，中英混排 | 可搜索 PDF（PDF/A-2b） | 首次 ~80s（含模型加载），之后约 3~6s/页 |
| **Tesseract 5**（tessdata_best） | 本地 | 纯英文、追求快、机器很弱 | 可搜索 PDF（PDF/A-2b） | 约 2s/页 |
| **PaddleOCR 官方 API** | 云端（可选） | 手写、生僻字、表格/公式、不想吃 CPU | 可搜索 PDF（普通 PDF + 文本层）或 Markdown | 6 页合同约 1 分 43 秒 |

识别精度实测（同一批扫描件，关键词全串精确命中）：

| 样本 | RapidOCR | Tesseract（best） |
|---|---|---|
| 清晰中文合同（6 个关键词） | **6/6** | 4/6 |
| 倾斜 2° + 噪点 + JPEG 压缩 + 整页放反（7 个关键词） | **7/7** | 5/7 |

---

## 云端引擎（可选，PaddleOCR 官方托管 API）

不想装本地模型、或想让手写/表格更准，可以切到官方托管 API——**不需要本地部署任何模型**：

1. 打开 [AI Studio · PaddleOCR](https://aistudio.baidu.com/paddleocr)，右上角「API」复制示例代码里的 **Access Token**；
2. 界面右上角「API 设置」粘贴令牌 → 「测试连接」（只查一次空任务，不消耗额度）→ 保存；
3. 左侧引擎切到 **PaddleOCR（云端 · 最新模型）**，选模型提交。

| 模型 | 类型 | 说明 | 产出 |
|---|---|---|---|
| **PP-OCRv6**（默认） | OCR | 最新一代 OCR 产线 | 可搜索 PDF（不可见文本层） |
| PP-OCRv5 / PP-OCRv5-latin | OCR | 上一代主力 / 拉丁语系 | 可搜索 PDF |
| **PaddleOCR-VL-1.6** | 文档解析 | 2026-05 发布，OmniDocBench v1.6 96.3%，表格/公式/印章更强 | Markdown + TXT |
| PaddleOCR-VL-1.5 / VL / PP-StructureV3 | 文档解析 | 版面分析、异形框、印章 | Markdown |

实现要点（不是"接个接口就完事"）：官方返回的是**页面图像像素坐标**，本项目会下载该页图像量出像素尺寸，按 `页面 pt / 图像 px` 换算到 PDF 坐标，再用系统中文 TrueType 字体以 Tr 3 写入文本层，最后 `pikepdf` 叠加到原页。校验脚本 `scripts/check_cloud_layer.py` 可输出像素差与逐字符框描红图。

⚠️ 云端模式会把 PDF **上传到百度服务器**，涉密/内部文件请继续用本地引擎。免费额度按账号按天计，单文档建议 ≤ 100 页。

细节见 [docs/CLOUD-API.md](docs/CLOUD-API.md)。

---

## 界面里能做什么

| 区域 | 说明 |
|---|---|
| 顶部统计卡 | 任务总数 / 已完成 / 失败 / 处理页数 / 生成字符；点「已完成」「失败」直接筛出该类任务，再点一次回到全部 |
| 添加文件 | 点击选择或拖拽，支持一次多个 PDF |
| 识别设置 | 引擎三选一、输出格式（PDF/A-2b / PDF）、单任务线程（`-j`）、语言、导出 TXT、重做文本层、覆盖同名 |
| 任务队列 | 胶囊筛选（全部 / 进行中 / 已完成 / 失败 / 已跳过）、实时进度与阶段文字（分析页面 → 识别 → 重建 PDF → 等待内存），失败任务显示「原因 · 可重跑」，右上「↻ 一键重跑失败」批量重排 |
| 失败详情 | 选中失败任务时顶部横幅：一句话原因、原始报错（已剔除 traceback 栈帧）、针对性建议，以及「重跑这个任务 / 改用 Tesseract 重跑 / 看运行日志」 |
| 页面预览 | 原始页 / OCR 结果页并排，逐页翻看（缩放后拖动查看细节） |
| 文本层 | 直接看识别全文、字符统计、一键复制 |
| 检索测试 | 批量关键词 → 命中率环图 + 每词次数与页码，用来验收"到底搜不搜得到" |
| 运行日志 | 终端风格实时输出 OCRmyPDF 全过程 / 云端提交、轮询、下载、合成步骤 |
| 输出文件夹 | 一键打开结果目录（Docker 里为容器内 `/data/output`） |

滚动行为：整页可滚；宽屏时左侧设置栏吸顶并自身滚动；四个标签页各自独立滚动，长日志与长文本不会被截断。

---

## 目录结构

```
scanned-pdf-ocr-studio/
├── app/
│   ├── app.py              # FastAPI 服务：任务队列、进度解析、配置、下载
│   ├── cloud_api.py        # PaddleOCR 官方 API 客户端 + 文本层合成（reportlab/pikepdf）
│   └── static/             # 原生前端：index.html / style.css / app.js
├── docker/
│   ├── entrypoint.sh       # 建数据目录、写默认配置、启动服务
│   └── patch_rapidocr.py   # 关闭 RapidOCR 逐字框（否则编号被插空格）
├── scripts/
│   ├── make_demo_scan.py   # 生成虚构的"仿真扫描件"用于测试/截图
│   ├── mock_paddle_api.py  # 官方 API 的本地模拟服务（无令牌自测云端链路）
│   └── check_cloud_layer.py# 文本层校验：像素差 + 字符框描红
├── examples/               # 示例输入（内容全虚构）与输出
├── docs/                   # 部署、云端 API、FAQ、SEO/GEO 说明、落地页
├── Dockerfile / docker-compose.yml
└── requirements.txt
```

---

## 常见问题（FAQ）

**Q：会不会改动我的原始扫描画面？**
不会。文本层用 PDF 文本渲染模式 3（不可见），叠在原图之上。实测抽样像素差 0.06/255，肉眼不可见。

**Q：识别出来的字搜不到 / 编号被拆成单个字母？**
这是 RapidOCR 的 `return_word_box=True` 导致的（会把 `S5735-L48T4X-A1` 拆成 `S 5 7 3 5 ...`）。本项目已在代码与 Docker 构建期关掉该选项，见 `docker/patch_rapidocr.py`。

**Q：输出为什么是 PDF/A-2b？能改成普通 PDF 吗？**
PDF/A 是长库归档标准，字体嵌入、色彩空间都被规范化，适合"存十年"。界面「输出格式」可切普通 PDF，体积略小。

**Q：没有 Docker，Windows 老机器能跑吗？**
能。实测 Win10 1809 LTSC、3.9 GB 内存、非管理员：用 micromamba 装原生二进制（qpdf/tesseract/ghostscript/python）+ pip 装 ocrmypdf，无需 WSL、无需 Hyper-V。步骤见 [docs/DEPLOY-WINDOWS.md](docs/DEPLOY-WINDOWS.md)。

**Q：中文识别要额外下模型吗？**
本地引擎需要 `chi_sim` 语言包（Docker 镜像里已装）；纯 Python 部署时 `tesseract-ocr-chi-sim` 或 tessdata_best 的 `chi_sim.traineddata` 放进去即可。

**Q：任务失败了，但以前只说"退出码 6"，怎么知道原因？**
现在失败任务会带三层信息：① 一句话原因（密码保护 / PDF 结构损坏 / 原文件被占用 / 磁盘满 / 内存不足 / tessdata 缺失 / RapidOCR 初始化失败 等 10 类自动归类，云端错误按 auth/rate/limit/timeout 等归类）；② 原始报错（已剔除堆栈帧，只留关键几行）；③ 针对该原因的处理建议。界面上失败行直接显示"原因 · 可重跑"，选中后在详情顶部展开完整横幅。

**Q：怎么把失败的任务一次性重跑？**
左侧队列右上角「↻ 一键重跑失败 (N)」确认后调用 `POST /api/jobs/retry-failed`，把所有 `error` 任务重新排队；也可以只传 `{"ids": ["xxx"]}` 重跑指定几个。单个任务点「重跑」，或点「改用 Tesseract 重跑」换引擎再试——文件损坏、页数超限这类"重跑也不会成功"的任务，仍会失败但会给出对应建议。

**Q：并发调多少合适？**
代码里默认上限 10，实际并行数由可用内存自动节制（每个任务按 380 MB 估算，保留 180 MB 空闲）。4 GB 内存机器实测同时 2 个小任务稳定、强行拉高会触发"等待内存"排队；想更激进就把 `OCRUI_MEM_PER_JOB` 调小并盯着内存。


**Q：云端报「任务提交队列已满（HTTP 400）」怎么办？**
这是官方按令牌限制并发，不是你机器的问题。现在提交云端任务会自动串行（`OCRUI_API_CONCURRENT=1`），被拒后按 30/60/90/120 秒退避自动重试 5 次，多数情况会自己过去；仍失败就等几分钟再点重跑，或临时切本地引擎。

**Q：报「官方 API 单文档上限 100 页」怎么办？**
已经不需要手动处理了：云端任务超过 100 页会自动按 90 页一卷拆分、逐卷识别、**按页码顺序合并回一个 PDF**（页码连续、文本层完整），过程在日志里以 `[split] 第 k/n 卷` 呈现。只有你想自己在别处分卷时才用 `python scripts/split_for_cloud.py 大文件.pdf --pages 90`。另外本地引擎本来就没有页数限制。

**Q：报「系统缺少可用中文字体」怎么办？**
云端模式需要在本机写一层中文字体才能生成文本层。程序会自动依次尝试 `simhei.ttf`、`msyh.ttc`、`simsun.ttc`、`Deng.ttf`、`msjh.ttc` 以及 `assets/fonts/`、`data/fonts/` 下的字体；想指定就用 `OCRUI_FONT=/路径/字体.ttf`。失败信息现在会带上具体原因（例如字体文件损坏、内存不足读不出来），不再是笼统的“缺字体”。


**Q：能不能批量处理整个文件夹？**
可以。Web 端拖多个文件即可；命令行用 `ocrmypdf -l chi_sim+eng --deskew --rotate-pages in.pdf out.pdf` 循环，或直接调用本项目服务。

**Q：多人用 / 放在内网服务器上安全吗？**
默认只监听 `127.0.0.1`（本地）。放内网时建议用 Nginx 反代 + Basic Auth，或只暴露给固定网段；本次不内置登录，避免给人"以为很安全"的错觉。

**Q：会收集我的文件或数据吗？**
不会。项目无任何埋点、无遥测；只有你主动配置云端令牌并选择云端引擎时，文件才会发往 PaddleOCR 官方接口。

**Q：支持 macOS / Linux 桌面吗？**
服务端是跨平台的（`python app/app.py`），只需要系统有 tesseract/ghostscript/qpdf。Windows 上的 GUI 快捷方式仅是本机便利封装。

**Q：许可证？**
MIT，可商用、可修改、可再分发，保留版权声明即可。

---

## 技术栈

FastAPI + uvicorn（后端）· 原生 HTML/CSS/JS（前端，零依赖）· OCRmyPDF 17.x（OCR 编排/纠偏/PDF-A 转换）· RapidOCR（onnxruntime）· Tesseract 5 · Ghostscript · qpdf · pikepdf · reportlab · Pillow

---

## English quickstart

**Scanned-PDF OCR Studio** turns image-only scanned PDFs into **searchable PDF/A** files by adding an *invisible* OCR text layer — the page pixels stay untouched, but text becomes selectable, copyable and indexable.

```bash
git clone https://github.com/Jeephan/scanned-pdf-ocr-studio.git
cd scanned-pdf-ocr-studio
docker compose up -d --build     # → http://localhost:8848
```

- Offline by default: RapidOCR (Chinese-first) + Tesseract 5 run locally, no uploads.
- Optional cloud engine: PaddleOCR hosted API (`PP-OCRv6`, `PaddleOCR-VL-1.6`), token entered in the UI, stored locally only.
- Output: PDF/A-2b with a Tr-3 invisible text layer, verified pixel-identical to the source scan.
- Full English notes: [README.en.md](README.en.md) · Docker details: [docs/DEPLOY-DOCKER.md](docs/DEPLOY-DOCKER.md)

---

## 贡献 / 反馈

欢迎 Issue 与 PR：新语言包、批量脚本、部署方式、UI 细节都可以聊。提交前请看 [CONTRIBUTING.md](CONTRIBUTING.md)。
如果这个项目帮你省了时间，点个 ⭐ 是最实在的支持。

## License

[MIT](LICENSE) © scanned-pdf-ocr-studio contributors
