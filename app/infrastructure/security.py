"""Sikkerhed for REST-API'et: API-nøgle og sikkerheds-headere.

API-nøgle
---------
Alle endpoints, der ÆNDRER noget (POST under /api/...), kræver headeren `X-API-Key`.
Læse-endpoints (GET), /health, /docs og de to beregnings-endpoints
(/temperature/recommendation og /temperature/anomaly), der ikke ændrer noget, er åbne.

Nøglen sættes i .env (API_KEY=...) eller som miljøvariabel. `python3 start.py` laver
selv en tilfældig nøgle i .env første gang, så det virker lokalt uden opsætning:
dashboardet får nøglen automatisk, når det åbnes fra samme maskine (127.0.0.1/localhost).
Åbnes dashboardet fra en anden maskine, beder det om nøglen.

Er der ingen nøgle (API_KEY tom), er kontrollen slået fra, og der skrives en advarsel
i loggen. Det er kun beregnet til lokal udvikling og tests. Sæt REQUIRE_API_KEY=1
(gøres i Dockerfile) for at nægte at starte uden nøgle.

Nøglen sammenlignes i konstant tid (secrets.compare_digest) og skrives aldrig i logs.
"""

import os
import secrets
from typing import Optional

from fastapi import HTTPException, Request, Security
from fastapi.security import APIKeyHeader

from app.infrastructure.email_notifier import read_env_file
from app.infrastructure.log import get_logger

logger = get_logger()
API_KEY_HEADER = "X-API-Key"
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
# Headere, der lægges på alle svar (beskytter dashboardet i browseren)
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
}

api_key_header = APIKeyHeader(name=API_KEY_HEADER, auto_error=False,
                              description="API-nøglen fra .env (API_KEY)")


def load_api_key() -> str:
    """Miljøvariablen API_KEY vinder over .env (testene sætter den til tom)."""
    if "API_KEY" in os.environ:
        return os.environ["API_KEY"].strip()
    return read_env_file().get("API_KEY", "").strip()


class ApiKeySettings:
    def __init__(self, key: Optional[str] = None, required: Optional[bool] = None):
        self.key = load_api_key() if key is None else key
        if required is None:
            required = os.environ.get("REQUIRE_API_KEY", "") == "1"
        if required and not self.key:
            raise RuntimeError("REQUIRE_API_KEY=1, men API_KEY er ikke sat.")
        if not self.key:
            logger.warning("SIKKERHED API-nøgle er ikke sat: ændrende endpoints er åbne "
                           "(kun til lokal udvikling). Kør start.py eller sæt API_KEY i .env.")

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    def is_valid(self, candidate: Optional[str]) -> bool:
        if not self.enabled:
            return True
        return bool(candidate) and secrets.compare_digest(candidate.encode(), self.key.encode())


api_keys = ApiKeySettings()


def require_api_key(request: Request, key: Optional[str] = Security(api_key_header)) -> None:
    """FastAPI-afhængighed: afvis kaldet med 401, hvis nøglen mangler eller er forkert."""
    request.state.authorized = api_keys.is_valid(key)
    if not request.state.authorized:
        raise HTTPException(401, "Manglende eller forkert API-nøgle (header X-API-Key).",
                            headers={"WWW-Authenticate": "ApiKey"})


def is_local_request(request: Request) -> bool:
    """Kommer kaldet fra denne maskine, og er adressen en lokal adresse?

    Begge dele tjekkes: Host-headeren beskytter mod "DNS rebinding", hvor en fremmed
    hjemmeside får browseren til at kalde 127.0.0.1 under sit eget domænenavn.
    """
    client = request.client.host if request.client else ""
    return client in LOCAL_HOSTS and (request.url.hostname or "") in LOCAL_HOSTS
