"""Tests for creating, finding, listing, and dropping tables."""

import helpers

import unittest

from minidb.database import Database
from minidb.errors import SchemaError, TableExistsError, TableNotFoundError
from minidb.query import QueryResult


class DatabaseTests(unittest.TestCase):
    def test_create_table_returns_a_table_that_can_store_rows(self):
        db = Database()
        courses = db.create_table("courses", ["code", "title"])
        row_id = courses.insert({"code": "CS101", "title": "Python"})
        self.assertEqual(row_id, 1)
        self.assertIs(db.get_table("courses"), courses)

    def test_duplicate_table_name_is_rejected(self):
        db = Database()
        db.create_table("courses", ["code"])
        with self.assertRaises(TableExistsError):
            db.create_table("courses", ["title"])
        self.assertEqual(db.list_tables(), ["courses"])

    def test_missing_table_is_rejected(self):
        db = Database()
        with self.assertRaises(TableNotFoundError):
            db.get_table("courses")

    def test_list_tables_returns_names_in_creation_order(self):
        db = Database()
        db.create_table("courses", ["code"])
        db.create_table("grades", ["score"])
        self.assertEqual(db.list_tables(), ["courses", "grades"])

    def test_list_tables_returns_a_copy(self):
        db = Database()
        db.create_table("courses", ["code"])
        names = db.list_tables()
        names.append("grades")
        self.assertEqual(db.list_tables(), ["courses"])

    def test_drop_table_removes_it_from_the_database(self):
        db = Database()
        table = db.create_table("courses", ["code"])
        table.insert({"code": "CS101"})
        db.drop_table("courses")
        self.assertEqual(db.list_tables(), [])
        with self.assertRaises(TableNotFoundError):
            db.get_table("courses")
        # The object we already hold is still in memory. Drop only removes
        # it from the database, which is what save will write.
        self.assertEqual(table.count(), 1)
        db.create_table("courses", ["code"])
        self.assertEqual(db.get_table("courses").count(), 0)

    def test_drop_missing_table_is_rejected(self):
        db = Database()
        with self.assertRaises(TableNotFoundError):
            db.drop_table("courses")

    def test_invalid_table_name_is_rejected(self):
        db = Database()
        with self.assertRaises(SchemaError):
            db.create_table("study notes", ["title"])
        with self.assertRaises(SchemaError):
            db.create_table("select", ["title"])
        self.assertEqual(db.list_tables(), [])

    def test_execute_runs_sql_against_a_table_in_this_database(self):
        db = Database()
        db.create_table("courses", ["code", "title"])
        inserted = db.execute(
            "INSERT INTO courses (code, title) VALUES ('CS101', 'Python')"
        )
        self.assertIsInstance(inserted, QueryResult)
        self.assertEqual(inserted.row_ids, [1])
        selected = db.execute("SELECT title FROM courses WHERE code = 'CS101'")
        self.assertEqual(selected.rows, [{"title": "Python"}])


if __name__ == "__main__":
    unittest.main()
