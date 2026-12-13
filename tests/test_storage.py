"""Tests for JSON snapshots, atomic writes, and invalid files."""

import helpers

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from minidb.database import Database
from minidb.errors import StorageError


class StorageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.directory = Path(self._tmp.name)

    def test_save_and_load_round_trip_rows_ids_and_indexes(self):
        db = Database()
        cards = db.create_table("cards", ["name", "type", "power"])
        notes = db.create_table("notes", ["label", "flag", "comment", "ratio"])
        cards.insert({"name": "Pikachu", "type": "Electric", "power": 55})
        cards.insert({"name": "Charmander", "type": "Fire", "power": 52})
        cards.delete(where=lambda row: row["name"] == "Pikachu")
        cards.insert({"name": "Mew", "type": "Psychic", "power": 100})
        cards.create_index("name")
        notes.insert({"label": "review", "flag": True, "comment": None, "ratio": 1.5})
        path = self.directory / "binder.json"
        db.save(path)

        loaded = Database.load(path)
        self.assertEqual(loaded.list_tables(), ["cards", "notes"])
        restored = loaded.get_table("cards")
        self.assertEqual(
            [row["name"] for row in restored.select()],
            ["Charmander", "Mew"],
        )
        self.assertTrue(restored.has_index("name"))
        self.assertEqual(restored.find("name", "Mew")[0]["power"], 100)
        self.assertEqual(restored.checked, 1)
        # The deleted id is not reused, and the next id survived the file.
        self.assertEqual(
            restored.insert({"name": "Jigglypuff", "type": "Fairy", "power": 40}),
            4,
        )
        note = loaded.get_table("notes").get(1)
        self.assertIs(note["flag"], True)
        self.assertIsNone(note["comment"])
        self.assertIsInstance(note["ratio"], float)
        self.assertEqual(note["ratio"], 1.5)
        self.assertEqual(list(self.directory.glob("*.tmp")), [])

    def test_save_creates_missing_parent_directories(self):
        db = Database()
        db.create_table("courses", ["code"])
        path = self.directory / "nested" / "study.json"
        db.save(path)
        self.assertTrue(path.is_file())
        self.assertEqual(Database.load(path).list_tables(), ["courses"])

    def test_load_missing_file_raises_storage_error(self):
        missing = self.directory / "missing.json"
        with self.assertRaises(StorageError) as caught:
            Database.load(missing)
        self.assertIn("not found", str(caught.exception))

    def test_load_invalid_json_raises_storage_error(self):
        path = self.directory / "broken.json"
        path.write_text("{", encoding="utf-8")
        with self.assertRaises(StorageError) as caught:
            Database.load(path)
        self.assertIn("not valid JSON", str(caught.exception))

    def test_load_rejects_a_file_that_is_not_an_object(self):
        path = self.directory / "list.json"
        path.write_text("[]\n", encoding="utf-8")
        with self.assertRaises(StorageError):
            Database.load(path)

    def test_load_rejects_the_wrong_format_version(self):
        path = self._write_document({"format": "minidb", "version": 2, "tables": {}})
        with self.assertRaises(StorageError) as caught:
            Database.load(path)
        self.assertIn("version 2", str(caught.exception))

    def test_load_rejects_an_unexpected_top_level_key(self):
        path = self._write_document(
            {"format": "minidb", "version": 1, "tables": {}, "extra": True}
        )
        with self.assertRaises(StorageError):
            Database.load(path)

    def test_load_rejects_duplicate_json_keys(self):
        path = self.directory / "dupes.json"
        path.write_text(
            '{"format": "minidb", "version": 1, "tables": {}, "format": "minidb"}\n',
            encoding="utf-8",
        )
        with self.assertRaises(StorageError) as caught:
            Database.load(path)
        self.assertIn("duplicate key", str(caught.exception))

    def test_load_rejects_a_value_type_minidb_cannot_store(self):
        path = self._write_document(
            {
                "format": "minidb",
                "version": 1,
                "tables": {
                    "cards": {
                        "columns": ["name"],
                        "next_id": 2,
                        "rows": {"1": {"name": ["not", "a", "string"]}},
                        "indexes": [],
                    }
                },
            }
        )
        with self.assertRaises(StorageError) as caught:
            Database.load(path)
        self.assertIn("cannot store", str(caught.exception))

    def test_load_rejects_a_next_id_that_collides_with_a_row(self):
        path = self._write_document(
            {
                "format": "minidb",
                "version": 1,
                "tables": {
                    "cards": {
                        "columns": ["name"],
                        "next_id": 1,
                        "rows": {"1": {"name": "Pikachu"}},
                        "indexes": [],
                    }
                },
            }
        )
        with self.assertRaises(StorageError) as caught:
            Database.load(path)
        self.assertIn("next_id", str(caught.exception))

    def test_load_rejects_nan(self):
        path = self.directory / "nan.json"
        path.write_text(
            '{"format": "minidb", "version": 1, "tables": {"cards": '
            '{"columns": ["power"], "next_id": 2, "rows": {"1": {"power": NaN}}, '
            '"indexes": []}}}\n',
            encoding="utf-8",
        )
        with self.assertRaises(StorageError) as caught:
            Database.load(path)
        self.assertIn("NaN", str(caught.exception))

    def test_failed_replace_leaves_the_original_file_unchanged(self):
        path = self.directory / "binder.json"
        db = Database()
        cards = db.create_table("cards", ["name"])
        cards.insert({"name": "old"})
        db.save(path)

        cards.insert({"name": "new"})
        with patch("minidb.storage.os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(StorageError):
                db.save(path)

        loaded = Database.load(path)
        self.assertEqual(
            [row["name"] for row in loaded.get_table("cards").select()],
            ["old"],
        )
        self.assertEqual(list(self.directory.glob("*.tmp")), [])

    def test_dropped_tables_are_not_written(self):
        db = Database()
        kept = db.create_table("courses", ["code"])
        dropped = db.create_table("grades", ["score"])
        kept.insert({"code": "CS101"})
        dropped.insert({"score": 90})
        db.drop_table("grades")
        path = self.directory / "study.json"
        db.save(path)
        loaded = Database.load(path)
        self.assertEqual(loaded.list_tables(), ["courses"])
        # The dropped object still exists in this process, but it was not saved.
        self.assertEqual(dropped.count(), 1)

    def _write_document(self, document: dict) -> Path:
        path = self.directory / "handwritten.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        return path


if __name__ == "__main__":
    unittest.main()
