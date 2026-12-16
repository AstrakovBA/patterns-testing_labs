"""Asynchronous persistence for the single-player high score."""

from __future__ import annotations

import json
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path


class HighScoreStore:
    """Save record updates in a worker and expose their result as a Future."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or Path.home() / ".coin_collector" / "high_score.json"
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="high-score")

    def save_score(self, score: int) -> Future[int]:
        if score < 0:
            raise ValueError("A score cannot be negative")
        return self._executor.submit(self._save_if_record, score)

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _save_if_record(self, score: int) -> int:
        best_score = self._read_best_score()
        if score <= best_score:
            return best_score

        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = self.path.with_suffix(self.path.suffix + ".tmp")
        try:
            with temporary_path.open("w", encoding="utf-8") as file:
                json.dump({"best_score": score}, file, indent=2)
            temporary_path.replace(self.path)
        except OSError:
            temporary_path.unlink(missing_ok=True)
            raise
        return score

    def _read_best_score(self) -> int:
        try:
            with self.path.open(encoding="utf-8") as file:
                data = json.load(file)
        except FileNotFoundError:
            return 0

        if (
            not isinstance(data, dict)
            or not isinstance(data.get("best_score"), int)
            or isinstance(data["best_score"], bool)
            or data["best_score"] < 0
        ):
            raise ValueError(f"Invalid high score data in {self.path}")
        return data["best_score"]
