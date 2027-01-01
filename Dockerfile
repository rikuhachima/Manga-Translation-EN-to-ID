FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-eng \
    fonts-dejavu-core \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Optional comic font matching Android ComingSoon.ttf
RUN mkdir -p /usr/share/fonts/truetype/comic && \
    curl -fsSL "https://github.com/google/fonts/raw/main/apache/comingsoon/ComingSoon-Regular.ttf" \
    -o /usr/share/fonts/truetype/comic/ComingSoon.ttf || true

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY manga_tl.py ocr.py renderer.py translator.py web_ui.py ./

ENV PORT=8080
EXPOSE 8080

CMD ["python", "manga_tl.py", "web", "--host", "0.0.0.0"]
