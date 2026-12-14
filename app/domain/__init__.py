"""Domænelaget (Domain-Driven Design).

Her ligger hotellets begreber uden teknik omkring: ingen web, ingen mail, ingen filer.

- value_objects.py: uforanderlige værdier (Temperature, Setpoint, RoomNumber)
- alert.py:         entiteten Alert (alarm / sag "Kræver tekniker")
- room.py:          entiteten Room (et hotelværelse)
- events.py:        domæne-events og en simpel event-bus
- repository.py:    grænsefladen RoomRepository (implementeres i infrastrukturlaget)

Domænets regler (styring, anomalier, agentens R1–R8, rumindstillinger) ligger i
app/control.py, app/anomaly.py, app/agent.py og app/room_settings.py. De er også en del
af domænet; se README, afsnittet "Arkitektur (DDD)". tests/test_architecture.py
kontrollerer, at domænet ikke afhænger af infrastruktur.
"""
