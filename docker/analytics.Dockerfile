# Analytics image: the platform packages plus MLflow and scikit-learn for shadow scoring.
# Kept separate so the platform image stays free of the ML stack.
FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml ./
RUN python -c "import tomllib; d = tomllib.load(open('pyproject.toml', 'rb')); print('\n'.join(d['project']['dependencies']))" > /tmp/requirements.txt \
    && echo "mlflow==2.19.0" >> /tmp/requirements.txt \
    && echo "scikit-learn==1.6.0" >> /tmp/requirements.txt \
    && pip install --no-cache-dir -r /tmp/requirements.txt

COPY packages packages
COPY services services
RUN pip install --no-cache-dir --no-deps .
COPY product-lines product-lines

RUN useradd --create-home --uid 1000 app && chown -R app /app
USER app
ENV PYTHONUNBUFFERED=1 PRODUCT_LINES_DIR=/app/product-lines
