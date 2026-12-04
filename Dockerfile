FROM python:3.11-slim

ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
ARG PRELOAD_EMBEDDINGS=1

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/src \
    HF_HOME=/opt/hf \
    DOCS_DIR=/data/documents \
    INDEX_DIR=/data/index \
    PRACTICE_DIR=/practice_set

WORKDIR /app

RUN pip install --no-cache-dir torch --index-url ${TORCH_INDEX}

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN if [ "$PRELOAD_EMBEDDINGS" = "1" ]; then \
      python -c "from huggingface_hub import snapshot_download; snapshot_download('BAAI/bge-m3', ignore_patterns=['onnx/*','imgs/*','*.onnx','*.msgpack','*.h5','*.ot','colbert_linear.pt','sparse_linear.pt'])"; \
    fi

COPY src ./src

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"

ENTRYPOINT ["python", "-m", "sfs_assistant"]
CMD ["serve"]
