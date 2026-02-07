FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# 确保日志目录存在
RUN mkdir -p logs

CMD ["python", "data_collector_service.py"]
