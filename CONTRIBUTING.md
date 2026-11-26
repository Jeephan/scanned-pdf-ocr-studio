# 贡献指南

谢谢愿意参与。这个项目刻意保持"小而完整"：一个 Python 服务、一个原生前端、一份 Docker 镜像，没有构建链、没有前端框架。改起来应该很轻。

## 环境

```bash
git clone https://github.com/Jeephan/scanned-pdf-ocr-studio.git
cd scanned-pdf-ocr-studio
python -m pip install -r requirements.txt
python -m pip install "ocrmypdf[rapidocr]"
python app/app.py            # http://127.0.0.1:8848
```

想验证云端链路但不想花额度：`python scripts/mock_paddle_api.py`（监听 8850，令牌填 `mock-token`），把界面里的服务地址指过去即可。

## 提 PR 之前

1. 服务能起来，`/api/status` 返回正常；
2. 用 `scripts/make_demo_scan.py` 生成示例件跑一遍，输出 PDF 能搜到文字；
3. 涉及文本层/坐标换算的改动，附上 `scripts/check_cloud_layer.py` 的像素差与字符框数量；
4. UI 改动请同时检查窄窗口（≈ 720px）与宽屏（≥ 1100px）两种布局，滚动不要被截断；
5. 不要在代码、文档、截图里出现真实合同、真实公司名、真实 token 或本机绝对路径。

## 代码风格

- Python：类型标注 + `from __future__ import annotations`，不再引入新的大依赖；
- 前端：原生 HTML/CSS/JS，**不许加 CDN 依赖**（内网离线可用是硬性要求）；
- 注释用中文写"为什么"，不用英文写"是什么"；
- 提交信息：`feat: ...` / `fix: ...` / `docs: ...`。

## 想要的方向（欢迎认领）

- 语言包扩展（日/韩/繁体）与自动检测
- 批量目录监听（watch folder）
- 任务导出/导入、断点续跑
- Apple Silicon 镜像构建
- 更细的版面分析（表格还原为 HTML）

## 安全问题

不要在公开 Issue 里贴令牌、合同样本或内部路径。发现安全问题的，请通过仓库 Security 页面的私密报告渠道提交。
