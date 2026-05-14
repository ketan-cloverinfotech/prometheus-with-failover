FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY discovery.py .
ENV DISCOVERY_CONFIG=/etc/discovery/config.yaml
EXPOSE 8000
CMD ["uvicorn", "discovery:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
