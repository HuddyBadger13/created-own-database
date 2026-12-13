"""Tests for the hash index on its own, outside a table."""

import helpers

import unittest

from minidb.errors import MiniDBError
from minidb.index import Index


class IndexTests(unittest.TestCase):
    def test_add_and_find_return_row_ids_for_a_value(self):
        index = Index("name")
        index.add("Pikachu", 1)
        self.assertEqual(index.find("Pikachu"), [1])
        self.assertEqual(index.find("Missing"), [])

    def test_duplicate_values_keep_every_row_id_in_insertion_order(self):
        index = Index("type")
        index.add("Electric", 1)
        index.add("Fire", 2)
        index.add("Electric", 4)
        self.assertEqual(index.find("Electric"), [1, 4])
        self.assertEqual(len(index), 3)

    def test_remove_drops_one_row_id_and_forgets_empty_values(self):
        index = Index("name")
        index.add("Pikachu", 1)
        index.add("Pikachu", 2)
        index.remove("Pikachu", 1)
        self.assertEqual(index.find("Pikachu"), [2])
        index.remove("Pikachu", 2)
        self.assertEqual(index.find("Pikachu"), [])
        self.assertEqual(index.as_dict(), {})
        self.assertEqual(len(index), 0)

    def test_find_returns_a_copy_so_callers_cannot_change_the_index(self):
        index = Index("name")
        index.add("Mew", 3)
        found = index.find("Mew")
        found.append(99)
        self.assertEqual(index.find("Mew"), [3])

    def test_remove_raises_when_the_row_is_not_indexed(self):
        index = Index("name")
        index.add("Mew", 3)
        with self.assertRaises(MiniDBError):
            index.remove("Mew", 4)
        with self.assertRaises(MiniDBError):
            index.remove("Missing", 3)
        self.assertEqual(index.find("Mew"), [3])

    def test_as_dict_returns_a_copy_of_every_entry(self):
        index = Index("power")
        index.add(10, 1)
        copied = index.as_dict()
        copied[10].append(5)
        copied[99] = [8]
        self.assertEqual(index.as_dict(), {10: [1]})


if __name__ == "__main__":
    unittest.main()
