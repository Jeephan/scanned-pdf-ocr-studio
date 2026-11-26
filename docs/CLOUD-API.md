# 云端引擎：PaddleOCR 官方托管 API

本地引擎（RapidOCR / Tesseract）已经够日常用。需要**手写、生僻字、表格与公式结构**时，可以切到 PaddleOCR 官方托管 API：识别在百度侧完成，本机不需要部署任何模型。

## 1. 这是哪一套 API

容易混淆的三个东西：

| 名称 | 是什么 | 本项目用不用 |
|---|---|---|
| **PaddleOCR 官方 API**（`paddleocr.aistudio-app.com`） | 官方 3.x 提供的**托管 Job 接口**，异步提交 + 轮询 | ✅ 用的就是它 |
| 百度智能云 OCR（`aip.baidubce.com`） | 另一套商业 OCR 产品，AK/SK 鉴权 | ❌ 不用 |
| 本地 PaddleOCR / PP-OCR 模型 | 需要自己部署推理服务 | ❌ 不部署 |

## 2. 协议（照官方 SDK 复刻）

| 步骤 | 请求 | 返回 |
|---|---|---|
| 提交 | `POST {base}/api/v2/ocr/jobs`，`multipart/form-data`：`model`、`optionalPayload`（JSON 字符串）、`file` | `{code:0, data:{jobId}}` |
| 轮询 | `GET {base}/api/v2/ocr/jobs/{jobId}` | `data.state ∈ pending / running / done / failed`、`data.extractProgress{totalPages,extractedPages}`、`data.resultUrl.jsonUrl`、`data.errorMsg` |
| 取结果 | `GET jsonUrl`（预签名地址） | JSONL，每行 `{result:{dataInfo, ocrResults:[{prunedResult, ocrImage, inputImage}]}}`；文档解析模型为 `layoutParsingResults:[{markdown:{text}}]` |

鉴权：`Authorization: Bearer <Access Token>`。错误码：401/403 令牌无效；429 限流；其他看 `msg`。

## 3. 令牌怎么拿

1. 打开 <https://aistudio.baidu.com/paddleocr>；
2. 页面右上角「API」→ 弹出示例代码，里面 `TOKEN = "..."` 就是 Access Token；
3. 粘到本工作台右上角「API 设置」→「测试连接」→ 保存。

「测试连接」的做法是 `GET` 一个不存在的 jobId：返回 401 说明令牌不对，返回其他状态说明服务可达、令牌有效。**不提交任务，不消耗额度。**

令牌只写在本机 `data/config.json`（Docker 为 `/data/config.json`），界面只回显末 4 位，留空则不覆盖已存令牌。

## 4. 模型清单

| 模型 | 类型 | 版本 / 亮点 | 本工作台产出 |
|---|---|---|---|
| **PP-OCRv6**（默认） | OCR | 最新一代 OCR 产线 | 可搜索 PDF（不可见文本层） |
| PP-OCRv5 | OCR | 上一代主力 | 同上 |
| PP-OCRv5-latin | OCR | 拉丁语系专用 | 同上 |
| **PaddleOCR-VL-1.6** | 文档解析 | 2026-05 发布，OmniDocBench v1.6 96.3% | Markdown + TXT |
| PaddleOCR-VL-1.5 | 文档解析 | 异形框定位、印章识别 | 同上 |
| PaddleOCR-VL / PP-StructureV3 | 文档解析 | 版面分析、表格/公式 | 同上 |

选 OCR 模型 → 得到**文本层 PDF**；选文档解析模型 → 得到 **Markdown**（含标题层级与表格），不生成 PDF 文本层。界面会按类型分组显示。

## 5. 坐标怎么换算（这部分最容易出错）

官方返回的 `rec_boxes` 是**页面图像的像素坐标**，不是 PDF 点坐标。做法：

1. 取该页的 `inputImage`（或 `ocrImage`）URL，下载图片，用 Pillow 读出 `img_w × img_h`；
2. 读 PDF 页面 `MediaBox` 得到 `w_pt × h_pt`；
3. 比例 `sx = w_pt / img_w`、`sy = h_pt / img_h`；
4. 字号取 `min(框高 × 0.9, 框宽 / 字宽 × 0.99)`，基线 `y = h_pt - y2*sy + size*0.2`；
5. 用 `setTextRenderMode(3)`（不可见）写入，再 `pikepdf.page.add_overlay` 叠加。

同一份 PDF 里页面尺寸相同则复用首屏换算；取不到图像时按 200 DPI 估算，并在日志里标注。

## 6. 结果怎么验

```bash
python scripts/check_cloud_layer.py 原件.pdf ocr结果.pdf --png check.png
```

输出两行关键指标：抽样像素差（应为 0 或个位数）、字符框数量；`check.png` 会把每个字符框描红，肉眼确认是否压在印刷字上。

## 7. 没有令牌也想测链路？

用本地模拟服务，它按官方协议返回 JSONL，并用本机 Tesseract 造"真值"词框：

```bash
python scripts/mock_paddle_api.py          # 监听 8850，令牌填 mock-token
# 界面上把「服务地址」改成 http://127.0.0.1:8850，令牌填 mock-token
```

这样能完整验证：提交 → 轮询 → 下载 → 合成文本层 → 合并 PDF，全程不花钱。测完记得把地址改回官方、令牌清空。

## 8. 限额与隐私

- 免费额度按账号按天计，超出按其价格；单文档建议 ≤ 100 页（超过请先拆分）。
- **云端模式会把 PDF 上传到百度服务器**。合同、身份证、内部资料请继续用本地引擎；判断标准很简单：这份文件能不能发给第三方。
- 请求超时、轮询总超时都在「API 设置」里可调（默认 180s / 1800s）。大文件、扫描质量差时适当加大。
