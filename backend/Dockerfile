FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 HF_HOME=/models/hf

RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY pyproject.toml ./
# Torch als reine CPU-Variante (kein CUDA-Ballast)
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch \
 && mkdir app && touch app/__init__.py \
 && pip install ".[nlp,llm,dev]" \
 && python -m spacy download de_core_news_md \
 && python -m spacy download en_core_web_md \
 && rm -rf app

# PDF-Export: Schriften mit voller deutscher Typografie; reportlab (eigene Schicht, damit Torch & Co. gecacht bleiben)
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/* \
 && pip install "reportlab>=4.2"

COPY . .
RUN pip install --no-deps -e .

CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8100"]
