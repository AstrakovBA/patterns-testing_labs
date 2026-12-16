import json
import tempfile
import unittest
from concurrent.futures import Future
from pathlib import Path

from coin_collector.high_score import HighScoreStore


class HighScoreStoreTests(unittest.TestCase):
    def test_future_resolves_to_new_best_and_lower_scores_keep_record(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scores" / "high_score.json"
            store = HighScoreStore(path)
            try:
                first_save = store.save_score(50)

                self.assertIsInstance(first_save, Future)
                self.assertEqual(first_save.result(timeout=2), 50)
                self.assertEqual(store.save_score(20).result(timeout=2), 50)
                self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"best_score": 50})
            finally:
                store.close()

    def test_invalid_persisted_score_is_reported_by_future(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "high_score.json"
            path.write_text('{"best_score": true}', encoding="utf-8")
            store = HighScoreStore(path)
            try:
                with self.assertRaisesRegex(ValueError, "Invalid high score data"):
                    store.save_score(10).result(timeout=2)
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
