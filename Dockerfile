FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 BIZMATH_AZURE_AUTH=managed-identity
WORKDIR /app
COPY requirements/base.txt requirements/platform.txt requirements/postgres.txt requirements/azure.txt ./requirements/
RUN python -m pip install --no-cache-dir -r requirements/postgres.txt -r requirements/azure.txt \
    && python -m pip check
COPY src/ src/
COPY data/metadata/azure_publication.json data/metadata/source_review.json data/metadata/report_sources.json data/metadata/wdi_series.json ./data/metadata/
USER 65532:65532
ENTRYPOINT ["python", "-m", "src.pipeline"]
CMD ["cloud-check"]
