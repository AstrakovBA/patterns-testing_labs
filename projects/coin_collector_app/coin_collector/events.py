"""Observer-based notifications for game events."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum


class GameEventType(Enum):
    COIN_COLLECTED = "coin_collected"
    PLAYER_DAMAGED = "player_damaged"
    GAME_FINISHED = "game_finished"


@dataclass(frozen=True)
class GameEvent:
    type: GameEventType
    value: int = 0
    message: str = ""


GameEventObserver = Callable[[GameEvent], None]


class GameEventBus:
    """Publish game events to a snapshot of the current observers."""

    def __init__(self) -> None:
        self._observers: list[GameEventObserver] = []

    def subscribe(self, observer: GameEventObserver) -> None:
        if observer not in self._observers:
            self._observers.append(observer)

    def unsubscribe(self, observer: GameEventObserver) -> None:
        self._observers.remove(observer)

    def publish(self, event: GameEvent) -> None:
        for observer in tuple(self._observers):
            observer(event)
