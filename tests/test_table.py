"""Tests for schema rules, rows, scans, and index maintenance on one table."""

import helpers

import unittest

from minidb.errors import (
    ColumnNotFoundError,
    RowNotFoundError,
    SchemaError,
    ValidationError,
)
from minidb.table import Table


def cards() -> Table:
    table = Table("cards", ["name", "type", "power"])
    table.insert({"name": "Pikachu", "type": "Electric", "power": 55})
    table.insert({"name": "Charmander", "type": "Fire", "power": 52})
    table.insert({"name": "Magikarp", "type": "Water", "power": 10})
    return table


class SchemaTests(unittest.TestCase):
    def test_create_table_keeps_column_order(self):
        table = Table("cards", ["name", "type", "power"])
        self.assertEqual(table.columns, ("name", "type", "power"))
        self.assertEqual(table.count(), 0)
        self.assertEqual(table.next_id, 1)

    def test_empty_column_list_is_rejected(self):
        with self.assertRaises(SchemaError):
            Table("cards", [])

    def test_a_string_is_not_accepted_as_a_column_list(self):
        with self.assertRaises(SchemaError):
            Table("cards", "name")

    def test_duplicate_columns_are_rejected(self):
        with self.assertRaises(SchemaError):
            Table("cards", ["name", "name"])

    def test_invalid_column_names_are_rejected(self):
        for name in ("", "1power", "card name", "power-level", "type!"):
            with self.subTest(name=name):
                with self.assertRaises(SchemaError):
                    Table("cards", [name])

    def test_reserved_column_names_are_rejected(self):
        with self.assertRaises(SchemaError):
            Table("cards", ["select"])

    def test_invalid_table_names_are_rejected(self):
        with self.assertRaises(SchemaError):
            Table("card catalog", ["name"])
        with self.assertRaises(SchemaError):
            Table("from", ["name"])


class RowTests(unittest.TestCase):
    def test_insert_assigns_row_ids_starting_at_one(self):
        table = Table("cards", ["name"])
        first = table.insert({"name": "Pikachu"})
        second = table.insert({"name": "Raichu"})
        self.assertEqual((first, second), (1, 2))
        self.assertEqual(table.next_id, 3)
        self.assertEqual(table.get(1), {"name": "Pikachu"})
        self.assertEqual(table.count(), 2)

    def test_insert_accepts_columns_in_any_order_and_stores_schema_order(self):
        table = Table("cards", ["name", "power"])
        table.insert({"power": 55, "name": "Pikachu"})
        self.assertEqual(list(table.get(1)), ["name", "power"])

    def test_insert_rejects_a_row_that_is_missing_a_column(self):
        table = Table("cards", ["name", "power"])
        with self.assertRaises(ValidationError) as caught:
            table.insert({"name": "Pikachu"})
        self.assertIn("missing", str(caught.exception))
        self.assertEqual(table.count(), 0)

    def test_insert_rejects_a_row_that_has_an_extra_column(self):
        table = Table("cards", ["name"])
        with self.assertRaises(ValidationError) as caught:
            table.insert({"name": "Pikachu", "power": 55})
        self.assertIn("unexpected", str(caught.exception))
        self.assertEqual(table.count(), 0)

    def test_insert_reports_missing_and_extra_columns_together(self):
        table = Table("cards", ["name", "power"])
        with self.assertRaises(ValidationError) as caught:
            table.insert({"name": "Pikachu", "type": "Electric"})
        message = str(caught.exception)
        self.assertIn("missing", message)
        self.assertIn("unexpected", message)

    def test_insert_rejects_a_row_that_is_not_a_dictionary(self):
        table = Table("cards", ["name"])
        with self.assertRaises(ValidationError):
            table.insert(["Pikachu"])

    def test_insert_rejects_unsupported_value_types(self):
        table = Table("cards", ["name", "tags"])
        for value in (["Electric"], {"power": 1}, b"Pikachu", float("nan")):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    table.insert({"name": "Pikachu", "tags": value})
        self.assertEqual(table.count(), 0)

    def test_insert_stores_supported_scalars_including_null_and_bool(self):
        table = Table("notes", ["label", "flag", "amount", "ratio", "comment"])
        table.insert(
            {
                "label": "review",
                "flag": True,
                "amount": 3,
                "ratio": 1.5,
                "comment": None,
            }
        )
        self.assertEqual(
            table.get(1),
            {"label": "review", "flag": True, "amount": 3, "ratio": 1.5, "comment": None},
        )

    def test_insert_stores_a_copy_so_later_caller_edits_do_not_change_the_row(self):
        table = Table("cards", ["name"])
        row = {"name": "Pikachu"}
        table.insert(row)
        row["name"] = "Raichu"
        self.assertEqual(table.get(1), {"name": "Pikachu"})

    def test_select_without_where_returns_every_row_in_insertion_order(self):
        table = cards()
        self.assertEqual(
            [row["name"] for row in table.select()],
            ["Pikachu", "Charmander", "Magikarp"],
        )
        self.assertEqual(table.checked, 3)

    def test_select_with_where_returns_only_matching_rows_and_counts_the_scan(self):
        table = cards()
        strong = table.select(where=lambda row: row["power"] > 50)
        self.assertEqual([row["name"] for row in strong], ["Pikachu", "Charmander"])
        self.assertEqual(table.checked, 3)

    def test_select_can_return_a_subset_of_columns_in_the_requested_order(self):
        table = cards()
        rows = table.select(columns=["power", "name"])
        self.assertEqual(list(rows[0]), ["power", "name"])
        self.assertEqual(rows[0], {"power": 55, "name": "Pikachu"})

    def test_select_returns_copies_so_editing_a_result_does_not_change_the_table(self):
        table = cards()
        rows = table.select()
        rows[0]["name"] = "Changed"
        self.assertEqual(table.get(1)["name"], "Pikachu")

    def test_where_receives_a_copy_so_it_cannot_modify_the_stored_row(self):
        table = cards()

        def sneak(row):
            row["name"] = "Changed"
            return True

        table.select(where=sneak)
        self.assertEqual(table.get(1)["name"], "Pikachu")

    def test_select_on_an_empty_table_checks_zero_rows(self):
        table = Table("cards", ["name"])
        self.assertEqual(table.select(), [])
        self.assertEqual(table.checked, 0)

    def test_get_rejects_an_unknown_or_non_integer_id(self):
        table = cards()
        with self.assertRaises(RowNotFoundError):
            table.get(99)
        with self.assertRaises(ValidationError):
            table.get(True)
        with self.assertRaises(ValidationError):
            table.get("1")


class UpdateAndDeleteTests(unittest.TestCase):
    def test_update_changes_matching_rows_and_returns_the_count(self):
        table = cards()
        changed = table.update({"power": 60}, where=lambda row: row["name"] == "Pikachu")
        self.assertEqual(changed, 1)
        self.assertEqual(table.get(1)["power"], 60)
        self.assertEqual(table.get(2)["power"], 52)
        self.assertEqual(table.checked, 3)

    def test_update_with_no_match_returns_zero_and_leaves_rows_alone(self):
        table = cards()
        changed = table.update({"power": 1}, where=lambda row: row["name"] == "Mew")
        self.assertEqual(changed, 0)
        self.assertEqual(table.get(1)["power"], 55)

    def test_update_without_where_changes_every_row(self):
        table = cards()
        self.assertEqual(table.update({"power": 1}), 3)
        self.assertEqual([row["power"] for row in table.select()], [1, 1, 1])

    def test_update_rejects_an_unknown_column_before_changing_anything(self):
        table = cards()
        with self.assertRaises(ColumnNotFoundError):
            table.update({"level": 2}, where=lambda row: True)
        self.assertEqual(table.get(1)["power"], 55)

    def test_update_rejects_an_empty_assignment(self):
        table = cards()
        with self.assertRaises(ValidationError):
            table.update({})

    def test_update_rejects_an_unsupported_value_without_changing_the_row(self):
        table = cards()
        with self.assertRaises(ValidationError):
            table.update({"name": ["Pikachu"]})
        self.assertEqual(table.get(1)["name"], "Pikachu")

    def test_delete_removes_matching_rows_and_returns_the_count(self):
        table = cards()
        deleted = table.delete(where=lambda row: row["power"] < 50)
        self.assertEqual(deleted, 1)
        self.assertEqual(table.checked, 3)
        self.assertEqual(table.count(), 2)
        self.assertEqual([row["name"] for row in table.select()], ["Pikachu", "Charmander"])

    def test_delete_with_no_match_returns_zero(self):
        table = cards()
        self.assertEqual(table.delete(where=lambda row: row["name"] == "Mew"), 0)
        self.assertEqual(table.count(), 3)

    def test_delete_without_where_removes_every_row_but_does_not_reuse_ids(self):
        table = cards()
        self.assertEqual(table.delete(), 3)
        self.assertEqual(table.count(), 0)
        self.assertEqual(table.insert({"name": "Mew", "type": "Psychic", "power": 100}), 4)

    def test_delete_by_id_rejects_a_missing_id_before_deleting_any_listed_row(self):
        table = cards()
        with self.assertRaises(RowNotFoundError):
            table.delete_by_id([1, 99])
        self.assertEqual(table.count(), 3)


class IndexMaintenanceTests(unittest.TestCase):
    def test_find_without_an_index_scans_every_row(self):
        table = cards()
        self.assertEqual(table.explain("name"), "Full table scan on cards")
        found = table.find("name", "Charmander")
        self.assertEqual(found, [{"name": "Charmander", "type": "Fire", "power": 52}])
        self.assertEqual(table.checked, 3)

    def test_find_with_an_index_checks_only_matching_rows(self):
        table = Table("cards", ["name", "power"])
        for number in range(20):
            table.insert({"name": f"card-{number}", "power": number})
        table.insert({"name": "Charmander", "power": 52})
        table.find("name", "Charmander")
        self.assertEqual(table.checked, 21)

        table.create_index("name")
        self.assertEqual(table.explain("name"), "Index lookup on cards.name")
        found = table.find("name", "Charmander")
        self.assertEqual(found, [{"name": "Charmander", "power": 52}])
        self.assertEqual(table.checked, 1)
        self.assertEqual(table.find("name", "Missing"), [])
        self.assertEqual(table.checked, 0)

    def test_explain_does_not_change_how_many_rows_were_checked(self):
        table = cards()
        table.find("name", "Pikachu")
        seen = table.checked
        self.assertEqual(table.explain("name"), "Full table scan on cards")
        self.assertEqual(table.checked, seen)

    def test_python_where_scans_even_when_an_index_exists(self):
        table = cards()
        table.create_index("name")
        found = table.select(where=lambda row: row["name"] == "Charmander")
        self.assertEqual([row["name"] for row in found], ["Charmander"])
        self.assertEqual(table.checked, 3)

    def test_python_update_scans_even_when_an_index_exists(self):
        table = cards()
        table.create_index("name")
        changed = table.update({"power": 99}, where=lambda row: row["name"] == "Charmander")
        self.assertEqual(changed, 1)
        self.assertEqual(table.checked, 3)
        self.assertEqual(table.get(2)["power"], 99)

    def test_create_index_rejects_a_missing_column(self):
        table = cards()
        with self.assertRaises(ColumnNotFoundError):
            table.create_index("level")
        with self.assertRaises(ColumnNotFoundError):
            table.find("level", 1)
        with self.assertRaises(ColumnNotFoundError):
            table.explain("level")

    def test_insert_after_create_index_is_visible_to_find(self):
        table = cards()
        table.create_index("name")
        table.insert({"name": "Mew", "type": "Psychic", "power": 100})
        self.assertEqual(table.find("name", "Mew")[0]["power"], 100)
        self.assertEqual(table.checked, 1)

    def test_update_moves_an_index_entry_from_the_old_value_to_the_new_one(self):
        table = cards()
        table.create_index("type")
        table.create_index("name")
        changed = table.update({"type": "Fire"}, where=lambda row: row["name"] == "Pikachu")
        self.assertEqual(changed, 1)
        self.assertEqual([row["name"] for row in table.find("type", "Fire")], ["Charmander", "Pikachu"])
        self.assertEqual([row["name"] for row in table.find("type", "Electric")], [])
        self.assertEqual(table.find("name", "Pikachu")[0]["type"], "Fire")

    def test_delete_removes_the_row_from_every_index(self):
        table = cards()
        table.create_index("name")
        table.create_index("type")
        deleted = table.delete(where=lambda row: row["name"] == "Pikachu")
        self.assertEqual(deleted, 1)
        self.assertEqual(table.find("name", "Pikachu"), [])
        self.assertEqual(table.checked, 0)
        self.assertEqual([row["name"] for row in table.find("type", "Electric")], [])
        self.assertEqual(table.count(), 2)

    def test_rebuilding_an_index_keeps_current_rows(self):
        table = cards()
        table.create_index("name")
        table.delete(where=lambda row: row["name"] == "Magikarp")
        table.create_index("name")
        self.assertEqual(table.find("name", "Magikarp"), [])
        self.assertEqual(len(table.indexes["name"]), 2)

    def test_true_and_one_share_an_index_entry_because_python_treats_them_as_equal(self):
        table = Table("flags", ["value"])
        table.insert({"value": 1})
        table.insert({"value": True})
        table.create_index("value")
        self.assertEqual(len(table.find("value", 1)), 2)
        self.assertEqual(len(table.find("value", True)), 2)


if __name__ == "__main__":
    unittest.main()
