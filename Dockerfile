# VALGFRI: Docker er IKKE nødvendig for at køre prototypen. Brug `python3 start.py`.
# Denne fil viser, hvordan prototypen kan pakkes til en server:
#   docker build -t hotel-temp .
#   docker run -p 8000:8000 -e API_KEY=<lang-tilfældig-nøgle> hotel-temp
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    # I en container SKAL der være en API-nøgle (ellers nægter appen at starte)
    REQUIRE_API_KEY=1 \
    ALERT_EMAIL_DISABLED=1

WORKDIR /app
COPY requirements-lock.txt .
RUN pip install -r requirements-lock.txt

COPY app ./app
COPY data ./data
COPY static ./static
COPY tests ./tests

# Kør ikke som root (mindste rettigheder). Kun logs/ må skrives.
RUN useradd --create-home --uid 10001 appuser && mkdir -p logs && chown appuser logs
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
