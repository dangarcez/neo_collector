FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY neo_collectors ./neo_collectors
COPY examples ./examples

RUN pip install --no-cache-dir .

ENTRYPOINT ["neo-collectors"]
CMD ["--config", "/app/config.yml"]
