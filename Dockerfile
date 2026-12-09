# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-por tesseract-ocr-kor \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --shell /usr/sbin/nologin ram

WORKDIR /app
COPY requirements.txt ./
RUN --mount=type=secret,id=build_ca \
    if test -s /run/secrets/build_ca; then \
        PIP_CERT=/run/secrets/build_ca python -m pip install -r requirements.txt; \
    else \
        python -m pip install -r requirements.txt; \
    fi
COPY --chown=ram:ram . ./
USER ram
ENV PORT=10000
EXPOSE 10000
CMD ["sh", "-c", "exec python -m streamlit run app.py --server.address=0.0.0.0 --server.port=\"$PORT\""]
