"""Pygame application, screens, and the main game loop."""

from __future__ import annotations

import logging
from concurrent.futures import Future

import pygame

from coin_collector.audio import PygameSoundAdapter, SoundEffectsProxy
from coin_collector.entities import Coin, Hazard
from coin_collector.events import GameEvent, GameEventBus, GameEventType
from coin_collector.factory import ArcadeObjectFactory
from coin_collector.high_score import HighScoreStore
from coin_collector.input_adapter import InputFrame, PygameInputAdapter
from coin_collector.level import GameLevel, build_default_level, build_two_player_level
from coin_collector.level_selection import LevelSelectionMediator, create_level_catalog
from coin_collector.multiplayer import TwoPlayerMatch
from coin_collector.rendering import Color, PygameDrawingAPI
from coin_collector.settings import SettingsManager

WIDTH = 960
HEIGHT = 640
FPS = 60
BACKGROUND: Color = (22, 31, 49)
ARENA: Color = (30, 43, 64)
TEXT: Color = (237, 242, 250)
ACCENT: Color = (255, 200, 70)

logger = logging.getLogger(__name__)


class CoinCollectorApp:
    def __init__(self) -> None:
        pygame.init()
        pygame.display.set_caption("Собиратель монет")
        self.screen = pygame.display.set_mode((WIDTH, HEIGHT))
        self.drawing = PygameDrawingAPI(self.screen)
        self.clock = pygame.time.Clock()
        self.input_adapter = PygameInputAdapter()
        self.settings = SettingsManager()
        self.high_scores = HighScoreStore()
        self.audio = SoundEffectsProxy(
            PygameSoundAdapter(),
            lambda: self.settings.settings.sound_effects,
        )
        self.events = GameEventBus()
        self.events.subscribe(self._on_game_event)
        self.factory = ArcadeObjectFactory()
        self.level_selection = LevelSelectionMediator(
            create_level_catalog(),
            self.factory,
            (WIDTH, HEIGHT),
        )
        self.screen_name = "menu"
        self.menu_selection = 0
        self.settings_selection = 0
        self.running = True
        self.level: GameLevel | None = None
        self.match: TwoPlayerMatch | None = None
        self.score = 0
        self.message = ""
        self.high_score_future: Future[int] | None = None
        self.high_score_status = ""

    def run(self) -> None:
        try:
            while self.running:
                delta_time = min(self.clock.tick(FPS) / 1000.0, 0.05)
                frame = self.input_adapter.read(pygame.event.get(), pygame.key.get_pressed())
                if frame.quit_requested:
                    self.running = False
                elif self.screen_name == "menu":
                    self._handle_menu(frame)
                    self._draw_menu()
                elif self.screen_name == "settings":
                    self._handle_settings(frame)
                    self._draw_settings()
                elif self.screen_name == "level_selection":
                    self._handle_level_selection(frame)
                    self._draw_level_selection()
                elif self.screen_name == "playing":
                    self._update_game(frame, delta_time)
                    self._draw_game()
                else:
                    self._handle_result(frame)
                    self._draw_result()
                pygame.display.flip()
        finally:
            self.high_scores.close()
            pygame.quit()

    def _handle_menu(self, frame: InputFrame) -> None:
        if "up" in frame.pressed:
            self.menu_selection = (self.menu_selection - 1) % 5
        if "down" in frame.pressed:
            self.menu_selection = (self.menu_selection + 1) % 5
        if "confirm" not in frame.pressed:
            return
        if self.menu_selection == 0:
            self._start_game()
        elif self.menu_selection == 1:
            self._start_two_player_game()
        elif self.menu_selection == 2:
            self.level_selection.begin()
            self.screen_name = "level_selection"
        elif self.menu_selection == 3:
            self.screen_name = "settings"
        else:
            self.running = False

    def _handle_settings(self, frame: InputFrame) -> None:
        if "back" in frame.pressed:
            self.screen_name = "menu"
            return
        if "up" in frame.pressed:
            self.settings_selection = (self.settings_selection - 1) % 3
        if "down" in frame.pressed:
            self.settings_selection = (self.settings_selection + 1) % 3
        activate = "confirm" in frame.pressed or "left" in frame.pressed or "right" in frame.pressed
        if not activate:
            return
        if self.settings_selection == 0:
            self.settings.toggle_sound()
        elif self.settings_selection == 1:
            self.settings.toggle_difficulty()
        else:
            self.screen_name = "menu"

    def _start_game(self) -> None:
        self.match = None
        self.level = build_default_level(self.factory, (WIDTH, HEIGHT))
        self.level.player.health = self.settings.settings.player_health
        self.score = 0
        self.message = ""
        self.screen_name = "playing"

    def _start_two_player_game(self) -> None:
        self.match = TwoPlayerMatch(build_two_player_level(self.factory, (WIDTH, HEIGHT)))
        self.level = self.match.level
        self.message = ""
        self.screen_name = "playing"

    def _handle_level_selection(self, frame: InputFrame) -> None:
        level = self.level_selection.handle(frame)
        if level is not None:
            self.match = None
            self.level = level
            self.level.player.health = self.settings.settings.player_health
            self.score = 0
            self.message = ""
            self.screen_name = "playing"
        elif self.level_selection.back_requested:
            self.screen_name = "menu"

    def _update_game(self, frame: InputFrame, delta_time: float) -> None:
        if self.match is not None:
            self._update_two_player_game(frame, delta_time)
            return
        if self.level is None:
            raise RuntimeError("Cannot update a game before starting a level")
        if "back" in frame.pressed:
            self.screen_name = "menu"
            return
        player = self.level.player
        player.update(frame, delta_time, self.level.bounds)
        for coin in self.level.coins:
            coin.update(delta_time)
        for hazard in self.level.hazards:
            hazard.update(player, self.level.bounds, delta_time)
        for coin in self.level.coins[:]:
            if player.rect.colliderect(coin.rect):
                self.level.coins.remove(coin)
                self.events.publish(GameEvent(GameEventType.COIN_COLLECTED, value=coin.value))
        for hazard in self.level.hazards:
            if player.rect.colliderect(hazard.rect) and player.take_damage(
                self.settings.settings.damage_cooldown
            ):
                logger.info("Player took damage; %s health remaining", player.health)
                self.events.publish(GameEvent(GameEventType.PLAYER_DAMAGED))
        if player.health <= 0:
            self.events.publish(
                GameEvent(GameEventType.GAME_FINISHED, message="Здоровье закончилось")
            )
        elif not self.level.coins:
            self.events.publish(
                GameEvent(GameEventType.GAME_FINISHED, message="Все монеты собраны!")
            )

    def _update_two_player_game(self, frame: InputFrame, delta_time: float) -> None:
        if self.match is None:
            raise RuntimeError("Cannot update a two-player game before starting a match")
        if "back" in frame.pressed:
            self.screen_name = "menu"
            return
        collected = self.match.update(
            InputFrame(movement=frame.player_one_movement),
            InputFrame(movement=frame.player_two_movement),
            delta_time,
        )
        for _ in range(collected):
            self.events.publish(GameEvent(GameEventType.COIN_COLLECTED))
        if self.match.finished:
            self.events.publish(
                GameEvent(GameEventType.GAME_FINISHED, message=self.match.result_message)
            )

    def _on_game_event(self, event: GameEvent) -> None:
        if event.type is GameEventType.COIN_COLLECTED:
            self.score += event.value
            self.audio.play("coin")
        elif event.type is GameEventType.PLAYER_DAMAGED:
            self.audio.play("hit")
        elif event.type is GameEventType.GAME_FINISHED:
            self.message = event.message
            self.screen_name = "result"
            if self.match is None:
                self.high_score_status = "Сохраняем лучший результат..."
                self.high_score_future = self.high_scores.save_score(self.score)

    def _draw_menu(self) -> None:
        self._background()
        self.drawing.text("СОБИРАТЕЛЬ МОНЕТ", (WIDTH // 2, 165), 64, ACCENT, centered=True)
        self.drawing.text("Собери монеты и избегай опасностей", (WIDTH // 2, 225), 27, TEXT, centered=True)
        self._draw_options(
            ("Одиночная игра", "Игра на двоих", "Выбор уровня", "Настройки", "Выход"),
            self.menu_selection,
            270,
        )
        self.drawing.text("Выбор: Enter", (WIDTH // 2, 560), 22, TEXT, centered=True)

    def _draw_level_selection(self) -> None:
        self._background()
        self.drawing.text("ВЫБОР УРОВНЯ", (WIDTH // 2, 145), 58, ACCENT, centered=True)
        self._draw_options(
            tuple(level.name for level in self.level_selection.levels),
            self.level_selection.selected_index,
            260,
        )
        self.drawing.text(
            self.level_selection.selected_level.description,
            (WIDTH // 2, 475),
            24,
            TEXT,
            centered=True,
        )
        self.drawing.text(
            "↑/↓ — выбрать · Enter — начать · Esc — назад",
            (WIDTH // 2, 555),
            22,
            TEXT,
            centered=True,
        )

    def _draw_settings(self) -> None:
        self._background()
        self.drawing.text("НАСТРОЙКИ", (WIDTH // 2, 140), 58, ACCENT, centered=True)
        sound = "Вкл." if self.settings.settings.sound_effects else "Выкл."
        difficulty = "Обычная" if self.settings.settings.difficulty == "normal" else "Сложная"
        options = (f"Звуковые эффекты: {sound}", f"Сложность: {difficulty}", "Назад")
        self._draw_options(options, self.settings_selection, 270)
        self.drawing.text("Выберите пункт стрелками; Enter или ←/→ — изменить", (WIDTH // 2, 505), 22, TEXT, centered=True)

    def _draw_options(self, options: tuple[str, ...], selection: int, start_y: int) -> None:
        for index, option in enumerate(options):
            color = ACCENT if index == selection else TEXT
            prefix = "›  " if index == selection else "   "
            self.drawing.text(prefix + option, (WIDTH // 2, start_y + index * 62), 34, color, centered=True)

    def _draw_game(self) -> None:
        self._background()
        assert self.level is not None
        self.drawing.rectangle(ARENA, self.level.bounds, 16)
        self.drawing.rectangle((60, 76, 101), self.level.bounds, 16, 4)
        if self.match is not None:
            self.drawing.text(
                f"Игрок 1: {self.match.coin_counts[0]} мон. / {self.match.scores[0]} очк.",
                (40, 25),
                24,
                (79, 190, 255),
            )
            self.drawing.text(
                f"Игрок 2: {self.match.coin_counts[1]} мон. / {self.match.scores[1]} очк.",
                (WIDTH - 340, 25),
                24,
                (255, 139, 85),
            )
            self.drawing.text("Стрелки / WASD", (WIDTH // 2, 35), 22, TEXT, centered=True)
            for coin in self.level.coins:
                coin.draw(self.drawing)
            self.match.players.draw(self.drawing)
            return
        self.drawing.text(f"Очки: {self.score}", (40, 25), 30, ACCENT)
        health = "♥ " * self.level.player.health
        self.drawing.text(f"Здоровье: {health}", (WIDTH - 245, 25), 30, (255, 112, 126))
        self.drawing.text("Esc — меню", (WIDTH // 2, 35), 22, TEXT, centered=True)
        for coin in self.level.coins:
            coin.draw(self.drawing)
        for hazard in self.level.hazards:
            hazard.draw(self.drawing)
        self.level.player.draw(self.drawing)

    def _handle_result(self, frame: InputFrame) -> None:
        if "confirm" in frame.pressed or "back" in frame.pressed:
            self.screen_name = "menu"

    def _draw_result(self) -> None:
        self._background()
        self.drawing.text(self.message, (WIDTH // 2, 230), 54, ACCENT, centered=True)
        if self.match is not None:
            self.drawing.text(
                (
                    f"Игрок 1: {self.match.coin_counts[0]} мон. / {self.match.scores[0]} очк.   "
                    f"Игрок 2: {self.match.coin_counts[1]} мон. / {self.match.scores[1]} очк."
                ),
                (WIDTH // 2, 315),
                30,
                TEXT,
                centered=True,
            )
        else:
            self.drawing.text(f"Ваш счёт: {self.score}", (WIDTH // 2, 315), 38, TEXT, centered=True)
            self._update_high_score_status()
            self.drawing.text(self.high_score_status, (WIDTH // 2, 365), 24, TEXT, centered=True)
        self.drawing.text("Enter или Esc — вернуться в меню", (WIDTH // 2, 410), 28, TEXT, centered=True)

    def _update_high_score_status(self) -> None:
        future = self.high_score_future
        if future is None or not future.done():
            return

        self.high_score_future = None
        try:
            best_score = future.result()
        except (OSError, ValueError) as error:
            logger.warning("Could not save high score: %s", error)
            self.high_score_status = "Не удалось сохранить рекорд"
        else:
            self.high_score_status = f"Лучший результат: {best_score}"

    def _background(self) -> None:
        self.screen.fill(BACKGROUND)
        for index in range(24):
            x = (index * 157 + 41) % WIDTH
            y = (index * 113 + 27) % HEIGHT
            radius = 1 + index % 2
            self.drawing.circle((53, 66, 89), (x, y), radius)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    CoinCollectorApp().run()
