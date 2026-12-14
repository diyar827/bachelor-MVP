"""Domæne-events: "noget vigtigt er sket" i domænet.

Domænet (Hotel) udgiver events, og infrastrukturen (mail, audit-log) lytter på dem.
Så ved domænet ikke, at der findes mail eller logfiler: det gør det nemt at teste
og at skifte infrastrukturen ud.
"""

from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable, DefaultDict, List, Optional, Type

from app.domain.alert import Alert


@dataclass(frozen=True)
class DomainEvent:
    """Fælles base for alle domæne-events."""


@dataclass(frozen=True)
class AlertRaised(DomainEvent):
    """En ny alarm er oprettet. notify=False: alarmen er en del af en samlet tekniker-sag."""

    alert: Alert
    room: Any = None
    notify: bool = True


@dataclass(frozen=True)
class TechnicianCaseOpened(DomainEvent):
    """R8: et værelse kræver en tekniker (sagen er også en alarm)."""

    alert: Alert
    room: Any = None


@dataclass(frozen=True)
class AlertAcknowledged(DomainEvent):
    """En medarbejder har kvitteret for en alarm."""

    alert: Alert
    room_unlocked: bool = False


Handler = Callable[[DomainEvent], None]


class EventBus:
    """En simpel, synkron event-bus i hukommelsen."""

    def __init__(self) -> None:
        self._handlers: DefaultDict[Type[DomainEvent], List[Handler]] = defaultdict(list)

    def subscribe(self, event_type: Type[DomainEvent], handler: Handler) -> None:
        self._handlers[event_type].append(handler)

    def publish(self, event: DomainEvent, on_error: Optional[Callable[[Exception], None]] = None) -> None:
        """Kald alle lyttere. En fejl i én lytter (fx mail) må ikke stoppe styringen."""
        for handler in list(self._handlers[type(event)]):
            try:
                handler(event)
            except Exception as exc:  # noqa: BLE001 - infrastrukturfejl må ikke vælte domænet
                if on_error:
                    on_error(exc)
