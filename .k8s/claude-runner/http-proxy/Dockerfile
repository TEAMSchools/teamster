# https://hub.docker.com/_/python
FROM python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# versions match uv.lock
RUN pip install --no-cache-dir requests==2.34.2 google-auth==2.63.5

COPY http_proxy.py /app/http_proxy.py

USER 10001:10001
EXPOSE 8080

ENTRYPOINT ["python", "/app/http_proxy.py"]
