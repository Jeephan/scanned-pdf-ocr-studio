# Scanned-PDF OCR Studio — 单容器镜像
# 底座用 OCRmyPDF 官方镜像（Tesseract / Ghostscript / qpdf / unpaper 都已就绪），
# 只在其上叠加 Web 服务与中文字体，避免从零装依赖。
FROM jbarlow83/ocrmypdf:latest

LABEL org.opencontainers.image.title="Scanned-PDF OCR Studio" \
      org.opencontainers.image.description="Web UI for turning scanned PDFs into searchable PDF/A with an invisible text layer (OCRmyPDF + RapidOCR/Tesseract + optional PaddleOCR cloud API)" \
      org.opencontainers.image.source="https://github.com/Jeephan/scanned-pdf-ocr-studio" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    OCRUI_PORT=8848 \
    OCRUI_DATA=/data \
    OCRUI_ROOT=/app \
    OMP_NUM_THREADS=2

USER root

# 中文语言包 + 一款 TrueType 中文字体（reportlab 合成文本层要用；Noto CJK 是 CFF 轮廓，reportlab 不支持）
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      tesseract-ocr-chi-sim \
      tesseract-ocr-chi-tra \
      tesseract-ocr-eng \
      fonts-wqy-microhei \
      fonts-wqy-zenhei \
      curl \
 && rm -rf /var/lib/apt/lists/*

# RapidOCR 作为默认识别引擎（与 OCRmyPDF 的 rapidocr 插件配套）
RUN pip install --no-cache-dir "ocrmypdf[rapidocr]" \
 && pip install --no-cache-dir \
      "fastapi>=0.110" \
      "uvicorn[standard]>=0.27" \
      "python-multipart>=0.0.9" \
      "requests>=2.31" \
      "reportlab>=4.0" \
      "pikepdf>=8.0" \
      "pillow>=10.0"

COPY app /app
COPY docker/patch_rapidocr.py /tmp/patch_rapidocr.py
COPY docker/entrypoint.sh /entrypoint.sh

# 关掉 RapidOCR 的 return_word_box：否则中英混排的字母数字串会被插空格，
# 检索时 "S5735-L48T4X-A1" 这类编号就搜不到了。
RUN python /tmp/patch_rapidocr.py && chmod +x /entrypoint.sh

VOLUME /data
EXPOSE 8848

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${OCRUI_PORT}/api/status" >/dev/null || exit 1

ENTRYPOINT ["/entrypoint.sh"]
