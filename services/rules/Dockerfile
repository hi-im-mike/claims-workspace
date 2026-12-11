# Build from the repository root: docker build -f services/rules/Dockerfile .
FROM python:3.12-slim

WORKDIR /app
COPY services/rules/pyproject.toml ./
RUN python -c "import tomllib; d = tomllib.load(open('pyproject.toml', 'rb')); p = d['project']; print('\n'.join(p['dependencies'] + p['optional-dependencies']['dev']))" > /tmp/requirements.txt \
    && pip install --no-cache-dir -r /tmp/requirements.txt

COPY services/rules/rules_engine rules_engine
COPY services/rules/contract contract
COPY services/rules/tests tests
COPY product-lines product-lines

RUN useradd --create-home --uid 1000 rules && chown -R rules /app
USER rules
ENV PYTHONUNBUFFERED=1 RULES_PACKS_DIR=/app/product-lines
EXPOSE 8002
HEALTHCHECK --interval=5s --retries=20 CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8002/healthz')"
CMD ["uvicorn", "rules_engine.app:app", "--host", "0.0.0.0", "--port", "8002"]
