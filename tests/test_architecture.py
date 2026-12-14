"""Arkitekturtest (DDD): domænelaget må ikke afhænge af web, mail, filer eller infrastruktur.

Testen læser importerne i domænets moduler og fejler, hvis nogen importerer noget
"forbudt". Så holdes lagdelingen, også når koden ændres senere.
"""

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "app"
DOMAIN_MODULES = sorted((APP / "domain").glob("*.py")) + [
    APP / "control.py",
    APP / "anomaly.py",
    APP / "agent.py",
    APP / "room_settings.py",
]
FORBIDDEN = ("fastapi", "starlette", "uvicorn", "smtplib", "subprocess", "app.main",
             "app.infrastructure")
# Logning er en tværgående funktion og er tilladt overalt
ALLOWED = ("app.infrastructure.log",)


def imports(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module


@pytest.mark.parametrize("path", DOMAIN_MODULES, ids=lambda p: p.name)
def test_domain_does_not_depend_on_infrastructure(path):
    bad = [
        name for name in imports(path)
        if name not in ALLOWED and any(name == f or name.startswith(f + ".") for f in FORBIDDEN)
    ]
    assert not bad, f"{path.name} importerer {bad}"
