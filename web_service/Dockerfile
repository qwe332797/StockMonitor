FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# 确保日志目录存在
RUN mkdir -p logs

EXPOSE 8000

CMD ["python", "web_server.py"]
