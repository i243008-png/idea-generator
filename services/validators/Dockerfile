FROM python:3.12-slim AS build
WORKDIR /app
COPY services/validators/requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim
RUN useradd -m app
WORKDIR /app
COPY --from=build /install /usr/local
COPY schemas ./schemas
COPY config ./config
COPY rubrics ./rubrics
COPY services/__init__.py ./services/__init__.py
COPY services/common ./services/common
COPY services/scorer/__init__.py ./services/scorer/__init__.py
COPY services/scorer/main.py ./services/scorer/main.py
COPY services/validators ./services/validators
USER app
EXPOSE 8000
CMD ["uvicorn", "services.validators.main:app", "--host", "0.0.0.0", "--port", "8000"]
