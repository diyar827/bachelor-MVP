"""Infrastrukturlaget: teknik, som domænet ikke skal kende til.

- email_notifier.py:  mails om alarmer via SMTP (STARTTLS), med grænse pr. minut
- log.py:             fælles driftslog (konsol)
- audit.py:           audit-log i JSON (logs/audit.jsonl)
- room_repository.py: værelser i hukommelsen, indlæst fra data/rooms.json
- event_handlers.py:  forbinder domæne-events med mail og audit-log
- security.py:        API-nøgle og sikkerheds-headere til REST-API'et
"""
