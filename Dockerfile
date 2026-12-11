# Platform image: api, legacy-sim, workers, intake and etl all run from this image with different commands.
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng poppler-utils curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml ./
RUN python -c "import tomllib; d = tomllib.load(open('pyproject.toml', 'rb')); p = d['project']; print('\n'.join(p['dependencies'] + p['optional-dependencies']['dev']))" > /tmp/requirements.txt \
    && pip install --no-cache-dir -r /tmp/requirements.txt

COPY packages packages
COPY services services
RUN pip install --no-cache-dir --no-deps .

COPY alembic.ini ./
COPY migrations migrations
COPY data data
COPY product-lines product-lines
COPY tests tests
COPY evals evals

RUN useradd --create-home --uid 1000 app \
    && mkdir -p /data/legacy /data/intake \
    && chown -R app /data /app
USER app
ENV PYTHONUNBUFFERED=1 PRODUCT_LINES_DIR=/app/product-lines LEGACY_SEED_DIR=/app/data/legacy-seed
