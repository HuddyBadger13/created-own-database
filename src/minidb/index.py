"""A hash index: one column value points at the row ids that contain it.

This is the same idea as a Python dictionary used as a book index.
It answers "which rows have this exact value?" It does not answer
"which rows are greater than this value?" Range queries still scan.
"""

from minidb.errors import MiniDBError


class Index:
    """Map one column's values to row ids.

    The map is a dictionary. Each key is a stored value. Each item is a
    list of integer row ids, in the order those rows were indexed.
    Lookup is average O(1) to find the list, then O(k) to read k matches.
    The index uses extra memory proportional to the number of rows.
    """

    def __init__(self, column: str) -> None:
        self.column = column
        self._entries: dict[object, list[int]] = {}

    def add(self, value: object, row_id: int) -> None:
        """Record that row_id contains value.

        Values must be hashable. MiniDB's table layer only stores
        null, bool, int, float, and str, which all are.
        """
        self._entries.setdefault(value, []).append(row_id)

    def remove(self, value: object, row_id: int) -> None:
        """Forget one row id for value.

        Raises MiniDBError if the pair is missing. That means the index
        and the table have drifted apart, which is a bug in the caller
        that updated rows without updating this index.
        """
        matches = self._entries.get(value)
        if matches is None or row_id not in matches:
            raise MiniDBError(
                f"index on {self.column!r} is missing row {row_id} for value {value!r}"
            )
        matches.remove(row_id)
        if not matches:
            del self._entries[value]

    def find(self, value: object) -> list[int]:
        """Return a copy of the row ids stored under value.

        The copy matters: a caller can sort or clear the returned list
        without changing the index. A missing value returns an empty list.
        """
        return list(self._entries.get(value, ()))

    def as_dict(self) -> dict[object, list[int]]:
        """Return a copy of the whole index, for printing and tests."""
        return {value: list(row_ids) for value, row_ids in self._entries.items()}

    def __len__(self) -> int:
        """Return how many row ids are indexed, not how many distinct values."""
        return sum(len(row_ids) for row_ids in self._entries.values())

    def __repr__(self) -> str:
        distinct = len(self._entries)
        return f"Index(column={self.column!r}, values={distinct}, rows={len(self)})"
