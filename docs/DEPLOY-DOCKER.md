# Docker 部署说明

## 1. 最短路径

```bash
docker compose up -d --build
```

打开 <http://localhost:8848>。首次构建要下载基础镜像与 apt/pip 依赖，约 1.5~2 GB，视网络 5~20 分钟。

## 2. 镜像里有什么

| 层 | 内容 |
|---|---|
| 底座 | `jbarlow83/ocrmypdf:latest`（OCRmyPDF + Tesseract 5 + Ghostscript + qpdf + unpaper） |
| apt | `tesseract-ocr-chi-sim`、`tesseract-ocr-chi-tra`、`tesseract-ocr-eng`、`fonts-wqy-microhei`、`fonts-wqy-zenhei`、`curl` |
| pip | `ocrmypdf[rapidocr]`（含 onnxruntime）、fastapi、uvicorn、python-multipart、requests、reportlab、pikepdf、pillow |
| 构建期补丁 | 关掉 RapidOCR 的 `return_word_box`，避免编号被插空格（`docker/patch_rapidocr.py`） |

中文字体是**必须**的：云端引擎要把识别结果写成文本层，reportlab 只吃 TrueType 轮廓，Noto Sans CJK 是 CFF 轮廓用不了，所以这里装文泉驿（`wqy-microhei` / `wqy-zenhei`）。

## 3. 目录与数据

| 容器内 | 宿主机（compose 默认） | 内容 |
|---|---|---|
| `/data/jobs` | `./data/jobs` | 每个任务一个 JSON（状态、进度、日志、文本层） |
| `/data/uploads` | `./data/uploads` | 上传原件副本 |
| `/data/output` | `./data/output` | OCR 结果 PDF / Markdown / TXT |
| `/data/config.json` | `./data/config.json` | PaddleOCR 令牌与模型设置 |

删容器、重建镜像都不影响这些数据。备份只需要拷 `./data`。

## 4. 常用操作

```bash
docker compose logs -f ocr-studio      # 看日志
docker compose restart ocr-studio      # 改完配置重启
docker compose down                    # 停止（数据保留）
docker compose up -d --build           # 拉新代码后重建
docker exec -it ocr-studio bash        # 进容器排查
```

## 5. 端口与访问控制

默认 `8848:8848`，仅本机可用的场景可以改成 `127.0.0.1:8848:8848`。

镜像**没有内置登录**。放到内网/公网时，请在前面加一层：

```nginx
server {
    listen 443 ssl;
    server_name ocr.example.com;
    client_max_body_size 300m;          # 大 PDF 必须放开

    location / {
        auth_basic "OCR";
        auth_basic_user_file /etc/nginx/.htpasswd;
        proxy_pass http://127.0.0.1:8848;
        proxy_read_timeout 3600;
        proxy_send_timeout 3600;
    }
}
```

任务接口是长轮询，反向代理的 `proxy_read_timeout` 建议 ≥ 1 小时，否则大文件会中途断连。

## 6. 资源建议

| 项目 | 建议 |
|---|---|
| 内存 | ≥ 2 GB（每页 OCR 峰值 200~400 MB；RapidOCR 首次加载模型约 500 MB） |
| CPU | 2 核起，`OCRUI_JOBS`（界面「并发进程」）建议 = 核数，别超过 4 |
| 磁盘 | 镜像 ~2 GB；输出 PDF 约为原件的 1.0~1.1 倍 |

内存吃紧时把「并发进程」调成 1，并设置 `OMP_NUM_THREADS=2`（compose 已默认）。

## 7. 排错

| 现象 | 原因 / 处理 |
|---|---|
| 容器起来但健康检查失败 | `curl` 没装（本镜像已装）；看 `docker logs` 是否有 Python 异常 |
| 上传后一直 0% | 看日志是否 `ocrmypdf: command not found`，说明 PATH 被覆盖 |
| 中文识别成乱码/方块 | `tesseract --list-langs` 里没有 `chi_sim` |
| 云端任务报「缺少可用中文字体」 | 镜像缺 wqy 字体，`fc-list :lang=zh` 检查 |
| 大 PDF 卡在 99% | 合并阶段吃内存，减少并发或提高内存上限 |
| 输出体积暴涨 | `--optimize 0` 是速度优先；可自行改成 1，或装 `pngquant`/`jbig2` |

## 8. 多架构 / 离线环境

- **ARM（Apple Silicon、ARM 服务器）**：`jbarlow83/ocrmypdf` 官方镜像对 arm64 支持不完整，建议 `docker build --platform linux/amd64` 走 Rosetta 或 QEMU，速度会打折。
- **完全离线**：先在联网机器 `docker save` → 目标机 `docker load`；apt/pip 依赖已在构建期固化，运行期不需要外网。

## 9. 校验镜像是否正常

```bash
curl -s http://localhost:8848/api/status | python -m json.tool
```

返回里应能看到 `ocr`（OCRmyPDF 版本）、`tess`、`gs`、`out_dir` 等字段；`out_dir` 应为 `/data/output`。
