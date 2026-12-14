"""Repository-grænseflade for værelser.

Domænet beskriver KUN, hvad det har brug for. Implementeringen (i hukommelsen, indlæst
fra data/rooms.json) ligger i app/infrastructure/room_repository.py. En database kunne
erstatte den uden at ændre domænet.
"""

from typing import Iterable, List, Optional, Protocol

from app.domain.room import Room


class RoomRepository(Protocol):
    def get(self, number: str) -> Optional[Room]: ...

    def add(self, room: Room) -> None: ...

    def all(self) -> Iterable[Room]: ...

    def numbers(self) -> List[str]: ...


class RoomCatalog(Protocol):
    """Hvilke værelsesnumre hotellet har (fx fra en fil eller et PMS-system)."""

    def room_numbers(self) -> List[str]: ...
