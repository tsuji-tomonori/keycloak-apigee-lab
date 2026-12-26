FROM node:24-bookworm-slim AS js
FROM python:3.12-slim-bookworm
COPY --from=js /usr/local/bin/node /usr/local/bin/node
RUN node --version
WORKDIR /lab
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN python -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt
COPY clients.json .
COPY config config
COPY actions actions
COPY app app
COPY apigee apigee
COPY tests tests
USER 10001:10001
