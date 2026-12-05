FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 KASM_USE_TRANSPORT=http KASM_USE_HOST=0.0.0.0 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright KASM_TRANSFER_DIR=/transfer
COPY . /src
RUN pip install --no-cache-dir /src \
    && python -m playwright install --with-deps chromium \
    && rm -rf /src /var/lib/apt/lists/* \
    && useradd --uid 1000 --create-home app \
    && mkdir /transfer && chown app:app /transfer
USER app
EXPOSE 8000
CMD ["kasm-use"]
