"""Tests for the SQL parser, planner, and statement execution."""

import helpers

import unittest

from minidb.database import Database
from minidb.errors import ColumnNotFoundError, QueryError, TableNotFoundError, ValidationError
from minidb.query import DeleteStatement, InsertStatement, SelectStatement, parse_sql


def sample() -> Database:
    db = Database()
    cards = db.create_table("cards", ["name", "type", "power"])
    cards.insert({"name": "Pikachu", "type": "Electric", "power": 55})
    cards.insert({"name": "Charmander", "type": "Fire", "power": 52})
    cards.insert({"name": "Magikarp", "type": "Water", "power": 10})
    cards.insert({"name": "Raichu", "type": "Electric", "power": 90})
    return db


class ParserTests(unittest.TestCase):
    def test_parse_select_keeps_the_table_columns_and_comparisons(self):
        statement = parse_sql(
            "SELECT name, power FROM cards WHERE power >= 50 AND type = 'Fire'"
        )
        self.assertIsInstance(statement, SelectStatement)
        self.assertEqual(statement.table, "cards")
        self.assertEqual(statement.columns, ("name", "power"))
        self.assertEqual(statement.where[0].column, "power")
        self.assertEqual(statement.where[0].op, ">=")
        self.assertEqual(statement.where[0].value, 50)
        self.assertEqual(statement.where[1].value, "Fire")

    def test_keywords_are_case_insensitive_and_a_trailing_semicolon_is_allowed(self):
        statement = parse_sql("select * from cards;")
        self.assertIsInstance(statement, SelectStatement)
        self.assertIsNone(statement.columns)
        self.assertEqual(statement.table, "cards")

    def test_string_escapes_null_booleans_and_negative_numbers(self):
        statement = parse_sql(
            "INSERT INTO people (name, nickname, active, score) "
            "VALUES ('O''Brien', NULL, TRUE, -2.5)"
        )
        self.assertIsInstance(statement, InsertStatement)
        self.assertEqual(statement.values, ("O'Brien", None, True, -2.5))

    def test_empty_sql_is_rejected(self):
        with self.assertRaises(QueryError):
            parse_sql("   ")

    def test_sql_must_be_a_string(self):
        with self.assertRaises(QueryError):
            parse_sql(None)

    def test_or_is_rejected(self):
        with self.assertRaises(QueryError) as caught:
            parse_sql("SELECT * FROM cards WHERE type = 'Fire' OR type = 'Water'")
        self.assertIn("OR is not supported", str(caught.exception))

    def test_a_second_statement_is_rejected(self):
        with self.assertRaises(QueryError) as caught:
            parse_sql("SELECT * FROM cards; SELECT * FROM cards")
        self.assertIn("only one statement", str(caught.exception))

    def test_join_create_and_comments_explain_why_they_are_rejected(self):
        with self.assertRaises(QueryError) as caught:
            parse_sql("SELECT * FROM cards JOIN grades")
        self.assertIn("JOIN is not supported", str(caught.exception))
        with self.assertRaises(QueryError) as caught:
            parse_sql("CREATE TABLE cards (name)")
        self.assertIn("Database.create_table", str(caught.exception))
        with self.assertRaises(QueryError) as caught:
            parse_sql("SELECT * FROM cards -- just the names")
        self.assertIn("comments are not supported", str(caught.exception))

    def test_an_unclosed_string_is_rejected(self):
        with self.assertRaises(QueryError) as caught:
            parse_sql("SELECT * FROM cards WHERE name = 'Pikachu")
        self.assertIn("closing quote", str(caught.exception))

    def test_delete_without_where_parses(self):
        statement = parse_sql("DELETE FROM cards")
        self.assertIsInstance(statement, DeleteStatement)
        self.assertEqual(statement.where, ())


class SelectExecutionTests(unittest.TestCase):
    def test_select_star_returns_every_column(self):
        result = sample().execute("SELECT * FROM cards")
        self.assertEqual(result.kind, "select")
        self.assertEqual(result.affected, 4)
        self.assertEqual(result.rows[0]["name"], "Pikachu")
        self.assertEqual(result.plan, "Full table scan on cards")
        self.assertEqual(result.rows_checked, 4)

    def test_select_columns_and_a_comparison(self):
        result = sample().execute("SELECT name FROM cards WHERE power > 50")
        self.assertEqual(
            [row["name"] for row in result.rows],
            ["Pikachu", "Charmander", "Raichu"],
        )
        self.assertEqual(result.plan, "Full table scan on cards")
        self.assertEqual(result.rows_checked, 4)

    def test_equality_uses_an_index_when_one_exists(self):
        db = sample()
        db.get_table("cards").create_index("name")
        result = db.execute("SELECT type, power FROM cards WHERE name = 'Charmander'")
        self.assertEqual(result.rows, [{"type": "Fire", "power": 52}])
        self.assertEqual(result.plan, "Index lookup on cards.name")
        self.assertEqual(result.rows_checked, 1)
        self.assertEqual(result.row_ids, [2])

    def test_a_missing_indexed_value_checks_zero_rows(self):
        db = sample()
        db.get_table("cards").create_index("name")
        result = db.execute("SELECT * FROM cards WHERE name = 'Mewtwo'")
        self.assertEqual(result.rows, [])
        self.assertEqual(result.rows_checked, 0)
        self.assertEqual(result.plan, "Index lookup on cards.name")

    def test_a_range_on_an_indexed_column_still_scans(self):
        db = sample()
        db.get_table("cards").create_index("power")
        result = db.execute("SELECT name FROM cards WHERE power > 50")
        self.assertEqual(result.plan, "Full table scan on cards")
        self.assertEqual(result.rows_checked, 4)

    def test_and_uses_the_first_indexed_equality_then_checks_the_rest(self):
        db = sample()
        db.get_table("cards").create_index("type")
        result = db.execute(
            "SELECT name FROM cards WHERE power > 50 AND type = 'Electric'"
        )
        self.assertEqual([row["name"] for row in result.rows], ["Pikachu", "Raichu"])
        self.assertEqual(
            result.plan,
            "Index lookup on cards.type, then check 1 more condition",
        )
        # Both Electric rows are index hits. The power comparison runs after that.
        self.assertEqual(result.rows_checked, 2)

    def test_two_indexed_equalities_use_the_first_one(self):
        db = sample()
        cards = db.get_table("cards")
        cards.create_index("type")
        cards.create_index("name")
        result = db.execute(
            "SELECT power FROM cards WHERE type = 'Fire' AND name = 'Charmander'"
        )
        self.assertEqual(result.rows, [{"power": 52}])
        self.assertIn("Index lookup on cards.type", result.plan)
        self.assertEqual(result.rows_checked, 1)

    def test_not_equal_scans_even_when_the_column_is_indexed(self):
        db = sample()
        db.get_table("cards").create_index("type")
        result = db.execute("SELECT name FROM cards WHERE type != 'Water'")
        self.assertEqual(result.affected, 3)
        self.assertEqual(result.plan, "Full table scan on cards")

    def test_null_equals_null_matches_because_minidb_uses_python_equality(self):
        db = Database()
        db.create_table("notes", ["label", "comment"])
        db.execute("INSERT INTO notes (label, comment) VALUES ('a', NULL)")
        db.execute("INSERT INTO notes (label, comment) VALUES ('b', 'kept')")
        result = db.execute("SELECT label FROM notes WHERE comment = NULL")
        self.assertEqual(result.rows, [{"label": "a"}])

    def test_comparing_incompatible_types_raises_query_error(self):
        db = sample()
        with self.assertRaises(QueryError) as caught:
            db.execute("SELECT * FROM cards WHERE name > 1")
        self.assertIn("cannot compare", str(caught.exception))
        self.assertEqual(db.get_table("cards").count(), 4)

    def test_unknown_table_and_column_are_rejected(self):
        db = sample()
        with self.assertRaises(TableNotFoundError):
            db.execute("SELECT * FROM missing")
        with self.assertRaises(ColumnNotFoundError):
            db.execute("SELECT level FROM cards")
        with self.assertRaises(ColumnNotFoundError):
            db.execute("SELECT * FROM cards WHERE level = 1")

    def test_duplicate_select_columns_are_rejected(self):
        with self.assertRaises(QueryError):
            sample().execute("SELECT name, name FROM cards")

    def test_tokens_do_not_require_spaces(self):
        result = sample().execute("SELECT*FROM cards WHERE name='Pikachu'")
        self.assertEqual(result.rows[0]["name"], "Pikachu")


class ChangeExecutionTests(unittest.TestCase):
    def test_insert_statement_returns_the_new_row_id(self):
        db = sample()
        result = db.execute(
            "INSERT INTO cards (power, name, type) VALUES (100, 'Mew', 'Psychic')"
        )
        self.assertEqual(result.kind, "insert")
        self.assertEqual(result.row_ids, [5])
        self.assertEqual(result.affected, 1)
        self.assertEqual(result.rows, [])
        self.assertEqual(result.plan, "Insert into cards")
        self.assertEqual(result.rows_checked, 0)
        self.assertEqual(db.get_table("cards").get(5)["name"], "Mew")

    def test_insert_rejects_the_wrong_number_of_values(self):
        db = sample()
        with self.assertRaises(QueryError):
            db.execute("INSERT INTO cards (name, type, power) VALUES ('Mew', 'Psychic')")
        self.assertEqual(db.get_table("cards").count(), 4)

    def test_insert_rejects_a_missing_schema_column(self):
        db = sample()
        with self.assertRaises(ValidationError) as caught:
            db.execute("INSERT INTO cards (name) VALUES ('Mew')")
        self.assertIn("missing", str(caught.exception))

    def test_update_statement_uses_an_index_and_returns_the_row_id(self):
        db = sample()
        db.get_table("cards").create_index("name")
        result = db.execute("UPDATE cards SET power = 60 WHERE name = 'Pikachu'")
        self.assertEqual(result.kind, "update")
        self.assertEqual(result.affected, 1)
        self.assertEqual(result.row_ids, [1])
        self.assertEqual(result.plan, "Index lookup on cards.name")
        self.assertEqual(result.rows_checked, 1)
        self.assertEqual(db.get_table("cards").get(1)["power"], 60)
        self.assertEqual(db.get_table("cards").find("name", "Pikachu")[0]["power"], 60)

    def test_update_without_where_changes_every_row(self):
        db = sample()
        result = db.execute("UPDATE cards SET power = 1")
        self.assertEqual(result.affected, 4)
        self.assertEqual(result.plan, "Full table scan on cards")
        self.assertEqual(result.rows_checked, 4)

    def test_update_rejects_a_repeated_column(self):
        with self.assertRaises(QueryError):
            sample().execute("UPDATE cards SET power = 1, power = 2")

    def test_delete_statement_removes_indexed_rows(self):
        db = sample()
        db.get_table("cards").create_index("type")
        result = db.execute("DELETE FROM cards WHERE type = 'Electric'")
        self.assertEqual(result.kind, "delete")
        self.assertEqual(result.affected, 2)
        self.assertEqual(result.row_ids, [1, 4])
        self.assertEqual(result.plan, "Index lookup on cards.type")
        self.assertEqual(result.rows_checked, 2)
        self.assertEqual(db.get_table("cards").count(), 2)
        self.assertEqual(db.get_table("cards").find("type", "Electric"), [])

    def test_delete_without_where_removes_every_row(self):
        db = sample()
        result = db.execute("DELETE FROM cards")
        self.assertEqual(result.affected, 4)
        self.assertEqual(db.get_table("cards").count(), 0)
        self.assertEqual(result.plan, "Full table scan on cards")


if __name__ == "__main__":
    unittest.main()
