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

# PDF-Export und Faktenkarten: Schriften mit voller deutscher Typografie (Inter für Karten); reportlab (eigene Schicht, damit Torch & Co. gecacht bleiben)
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core fonts-inter && rm -rf /var/lib/apt/lists/* \
 && pip install "reportlab>=4.2"

# Medien: ffmpeg (Audio aus Video/Podcast), yt-dlp + deno (YouTube-Untertitel), Pillow (Vorschaubilder), faster-whisper
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg unzip && rm -rf /var/lib/apt/lists/* \
 && curl -fsSL -o /tmp/deno.zip https://github.com/denoland/deno/releases/latest/download/deno-x86_64-unknown-linux-gnu.zip \
 && unzip -q /tmp/deno.zip -d /usr/local/bin && rm /tmp/deno.zip \
 && pip install "yt-dlp[default]>=2025.1" "pillow>=10" "faster-whisper>=1.1"

# Animierte Creator-Videos: Skia (Vektorgrafik; braucht EGL/GL), Piper (lokale Stimme), onnx (Wortzeiten der Stimme)
RUN apt-get update && apt-get install -y --no-install-recommends libegl1 libgl1 libfontconfig1 && rm -rf /var/lib/apt/lists/* \
 && pip install "skia-python>=138" "piper-tts>=1.9,<2" "onnx>=1.16"

COPY . .
RUN pip install --no-deps -e .

CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8100"]
