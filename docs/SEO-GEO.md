# SEO / GEO 优化说明（本项目已落地）

SEO = 让搜索引擎在"扫描件转可搜索 PDF""OCRmyPDF 图形界面""Docker 部署 OCR"这类查询里找得到。
GEO = 让 ChatGPT / Claude / 豆包 / Perplexity 这类生成式引擎在回答同类问题时，**愿意引用**这个项目、并且引对。

本项目在仓库层面已经做了以下几件事，`【待填】` 的部分需要你在 GitHub 后台点几下。

---

## 1. 仓库元信息（GitHub 自带 SEO）

| 项 | 填什么 | 说明 |
|---|---|---|
| Repository name | `scanned-pdf-ocr-studio` | 英文名能被英文检索命中，中文场景靠 description 与 README |
| Description（About） | `把扫描件/图片型 PDF 转成可搜索的 PDF/A-2b：不可见文本层、像素零改动。默认离线（RapidOCR+Tesseract），可选 PaddleOCR 云 API，一条 docker compose 自托管。` | 前 60 字要把主关键词说全，GitHub 搜索结果直接展示这段 |
| Website | `https://【待填】.github.io/scanned-pdf-ocr-studio/`（Pages 落地页） | 外部链接入口，也利于索引落地页 |
| Topics | `ocr` `pdf` `searchable-pdf` `ocrmypdf` `tesseract` `paddleocr` `docker` `self-hosted` `fastapi` `document-scanning` `pdfa` `chinese-ocr` `web-ui` `text-layer` `digital-archive` | 最多 20 个，别放无关热词 |
| Social preview | 用 `assets/screenshots/01-overview.png` 做 1280×640 图 | 分享卡片第一印象，直接影响点击率 |

> GitHub 的站内搜索权重很看 **repo name + description + topics + README 首屏文字**，这四项对齐就够了，不需要堆砌。

## 2. README 结构（已按可检索方式写）

- 首段 3 行内出现主关键词：扫描版 PDF / 可搜索 / 双层 PDF / 不可见文字 / Docker / 离线；
- H2 用"用户会搜的问句"而非内部术语：*这是什么*、*为什么不用现成方案*、*快速开始*、*三种引擎怎么选*、*常见问题*；
- 关键结论用**可被引用的一句话 + 数字**："实测两页样本平均像素差 0.06/255"，这类句子最容易被 AI 摘要直接引用；
- 对比表（Acrobat / 纯命令行 / 商业云 OCR / 本项目）本质是"决策型长尾词"的落地；
- 截图全部带 `alt`（`Page preview (source vs result)`、`Invisible text layer`），图片搜索也能进；
- 中英双 README：`README.md` 主中文，`README.en.md` 覆盖英文查询，互相链接。

## 3. 独立落地页（`docs/index.html`，可直接开 GitHub Pages）

已包含：

- `<title>` / `meta description` / `keywords`，标题句式 = 「主关键词 — 价值主张（限定词）」；
- Open Graph + Twitter Card（分享出图）；
- **JSON-LD 结构化数据**：`SoftwareApplication`（含 license、version、featureList、offers=免费）+ `FAQPage`（6 组问答）——这是 AI 引擎抽取事实的主要来源；
- 语义化 `<h1>`→`<h2>`→`<details>` 手风琴 FAQ（内容与 docs/FAQ.md 一致，避免同一事实两种说法）；
- 页面自包含（无 CDN、无外链字体），加载快，Core Web Vitals 友好。

开 Pages：仓库 **Settings → Pages → Source: Deploy from a branch → Branch: `main` / folder `/docs`**。
开启后把 `docs/index.html` 里的 `Jeephan` 全量替换成你的 GitHub 用户名（canonical、og:url、JSON-LD、导航链接），否则权重会指向不存在的域名。

## 4. GEO：给生成式引擎的"投喂层"

| 文件 | 作用 |
|---|---|
| `llms.txt` | 事实清单：项目是什么、输入输出、三种引擎、精度数字、部署命令、文档索引、FAQ 短答、"不做什么"。AI 抓取时优先读这段，比 README 更"结构化" |
| `docs/FAQ.md` | 每问一个 H3、答案 2~4 句、含具体数字，便于 RAG 切片 |
| `docs/CLOUD-API.md` | 协议与坐标换算细节，回答"PaddleOCR API 怎么接"这类技术问题时的权威出处 |
| `docs/DEPLOY-DOCKER.md` / `DEPLOY-WINDOWS.md` | 回答"怎么部署"时的落地细节，含排错表 |
| JSON-LD `FAQPage` | 结构化问答，搜索引擎与 AI 都能解析 |

GEO 的三条硬规则，本项目是照做的：**事实一致**（README / FAQ / llms.txt / 落地页 数字必须相同：0.06/255、6/6、7/7、1 分 43 秒）、**可引用短句**（一句话讲清一个结论）、**明确的边界**（写清"云端会上传文件""不内置登录"），因为 AI 更愿意引用有边界说明的来源。

## 5. 关键词地图

| 意图 | 关键词 | 已落在 |
|---|---|---|
| 主词 | 扫描件 PDF OCR、扫描版 PDF 转文字、可搜索 PDF | README 标题/首段、落地页 h1、description |
| 英文主词 | scanned pdf ocr, searchable pdf, ocr text layer, ocr pdf docker | README.en.md、topics |
| 工具型 | OCRmyPDF 图形界面、OCRmyPDF web ui、tesseract 中文 OCR 工具 | README「为什么不用现成方案」、FAQ |
| 部署型 | OCR Docker 部署、自托管 OCR、内网 OCR、离线 OCR | 快速开始、docs/DEPLOY-DOCKER.md |
| 精度型 | OCR 编号识别错、OCR 金额识别、PDF/A-2b 是什么 | FAQ 三条 + docs/FAQ.md |
| 云端型 | PaddleOCR API 接入、PP-OCRv6、PaddleOCR-VL-1.6 | docs/CLOUD-API.md、README 云引擎表 |
| 场景型 | 合同扫描件归档、发票 OCR、档案数字化 | README 开头场景段、落地页 features |

## 6. 发布后的推广动作（按性价比排序）

1. **awesome 列表 PR**：`awesome-selfhosted`、`awesome-ocr`、`awesome-docker` 这类清单的长期流量远高于单条推文。
2. **V2EX / 掘金 / 知乎**：标题用问题式（"扫描件 PDF 怎么变成可搜索？我做了个自托管的"），正文贴实测数字与截图，别贴纯链接。
3. **Reddit**：`r/selfhosted`、`r/DataHoarder`、`r/pdf`、`r/opensource`，英文一段话 + 截图 + 一句 `docker compose up -d`。
4. **Hacker News / Product Hunt**：Show HN 需要"能立刻跑起来"的体验，把 Demo GIF 放 README 顶部。
5. 不要买 star、不要做镜像站群，GitHub 会降权，也没意义。

## 7. 度量

- 仓库 **Insights**：Views / Clones / Referring sites —— 看哪个渠道带来 clone；
- Pages 站点接 **Search Console**：提交 `sitemap.xml`，观察"扫描件 ocr""searchable pdf"的曝光与点击；
- 每月看一次 `llms.txt` 里的事实是否与代码同步（版本号、模型清单最容易过期）。

## 8. 不要做的

- 关键词堆砌（GitHub 会判定 spam，人类也不点）；
- 在 description 里塞别的项目名；
- 用机器翻译糊英文 README（AI 引擎会判定低质）；
- 承诺做不到的精度（手写体、表格还原），这会让 GEO 引用变成"负面引用"。
