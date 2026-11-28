# 我的生活台 · 智能解析 API 容器
# 构建：docker build -t life-desk-llm:latest .
# 运行：docker run -d -p 8000:8000 --env-file .env --name life-desk-llm life-desk-llm:latest
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py core.py ./

EXPOSE 8000

# 监听 0.0.0.0 并读取 PORT，兼容云平台注入端口
CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}"]
