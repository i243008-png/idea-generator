FROM python:3.12-slim AS build
WORKDIR /app
COPY services/kb/requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim
RUN useradd -m app
WORKDIR /app
COPY --from=build /install /usr/local
COPY schemas ./schemas
COPY data/snapshots ./data/snapshots
COPY services/__init__.py ./services/__init__.py
COPY services/common ./services/common
COPY services/kb ./services/kb
USER app
EXPOSE 8000
CMD ["uvicorn", "services.kb.main:app", "--host", "0.0.0.0", "--port", "8000"]
