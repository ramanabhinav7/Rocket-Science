FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY app app
COPY web web
# Load the OCR engine once so a broken wheel shows up in the build log; the app also runs without OCR.
RUN python -c "import app.ocr" || echo "OCR warm-up failed; Sahayak will run without OCR"
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080}
