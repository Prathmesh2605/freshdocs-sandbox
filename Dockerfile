FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m -u 10001 freshdocs
COPY freshdocs ./freshdocs
USER freshdocs
EXPOSE 8000
CMD ["uvicorn","freshdocs.main:app","--host","0.0.0.0","--port","8000","--no-access-log"]
