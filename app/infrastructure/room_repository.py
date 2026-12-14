"""Repository for værelser: i hukommelsen, med værelsesnumre fra data/rooms.json.

Implementerer grænsefladerne RoomRepository og RoomCatalog fra app/domain/repository.py.
"""

import json
from pathlib import Path
from typing import Iterable, List, Optional

from app.domain.room import Room

ROOMS_FILE = Path(__file__).resolve().parents[2] / "data" / "rooms.json"


def load_room_numbers(path: Path = ROOMS_FILE) -> List[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [str(n) for n in data["rooms"]]


class JsonRoomCatalog:
    """Hotellets værelsesnumre fra en JSON-fil."""

    def __init__(self, path: Path = ROOMS_FILE):
        self.path = path

    def room_numbers(self) -> List[str]:
        return load_room_numbers(self.path)


class InMemoryRoomRepository(dict):
    """Værelser i hukommelsen, slået op på nummer.

    Den er også en almindelig dict (nummer -> Room), så eksisterende kode som
    `hotel.rooms["101"]` virker uændret.
    """

    def get(self, number: str, default: Optional[Room] = None) -> Optional[Room]:  # type: ignore[override]
        return super().get(number, default)

    def add(self, room: Room) -> None:
        self[room.number] = room

    def all(self) -> Iterable[Room]:
        return self.values()

    def numbers(self) -> List[str]:
        return list(self.keys())
