"""A small SQL parser and the planner that chooses a scan or an index.

The grammar is deliberately tiny:

    statement  = select | insert | update | delete
    select     = SELECT ( * | column , ... ) FROM table [ WHERE condition ]
    insert     = INSERT INTO table ( column , ... ) VALUES ( value , ... )
    update     = UPDATE table SET column = value , ... [ WHERE condition ]
    delete     = DELETE FROM table [ WHERE condition ]
    condition  = comparison ( AND comparison )*
    comparison = column ( = | != | <> | < | > | <= | >= ) value
    value      = number | 'string' | NULL | TRUE | FALSE | - number

One statement per call. An optional semicolon may end it. Strings use
single quotes, and a quote inside a string is written twice: 'O''Brien'.

OR, JOIN, ORDER BY, GROUP BY, and CREATE are rejected with a short reason.
The parser never calls eval. It only recognizes the grammar above.

A Python where function cannot use an index, because the function is a
black box. This planner can, because each comparison is a Predicate with
a column, an operator, and a value. Equality on a hash index becomes an
index lookup. Every other comparison is a full table scan.
"""

from dataclasses import dataclass

from minidb.errors import ColumnNotFoundError, QueryError
from minidb.table import Table

_COMPARISONS = {"=", "!=", "<>", "<", ">", "<=", ">="}
_KEYWORDS = frozenset(
    {
        "AND",
        "DELETE",
        "FALSE",
        "FROM",
        "INSERT",
        "INTO",
        "NOT",
        "NULL",
        "OR",
        "SELECT",
        "SET",
        "TRUE",
        "UPDATE",
        "VALUES",
        "WHERE",
    }
)
_TWO_CHAR_OPS = ("<>", "!=", "<=", ">=")
_HINTS = {
    "AS": "renaming columns with AS is not supported",
    "CREATE": "CREATE TABLE is not SQL here. Use Database.create_table().",
    "DROP": "DROP TABLE is not SQL here. Use Database.drop_table().",
    "GROUP": "GROUP BY is not supported",
    "INDEX": "CREATE INDEX is not SQL here. Use Table.create_index().",
    "JOIN": "JOIN is not supported. Query one table, then combine results in Python.",
    "LIMIT": "LIMIT is not supported",
    "NOT": "NOT is not supported",
    "OR": "OR is not supported. Combine conditions with AND, or run a second query.",
    "ORDER": "ORDER BY is not supported",
}


@dataclass
class Token:
    """One piece of SQL: a word, number, string, operator, or punctuation mark."""

    kind: str
    text: str
    value: object
    position: int


@dataclass(frozen=True)
class Predicate:
    """One comparison, such as power > 50."""

    column: str
    op: str
    value: object


@dataclass(frozen=True)
class SelectStatement:
    """SELECT columns FROM table, with an optional AND of comparisons."""

    table: str
    columns: tuple[str, ...] | None
    where: tuple[Predicate, ...]


@dataclass(frozen=True)
class InsertStatement:
    """INSERT INTO table (columns) VALUES (values) for exactly one row."""

    table: str
    columns: tuple[str, ...]
    values: tuple[object, ...]


@dataclass(frozen=True)
class UpdateStatement:
    """UPDATE table SET column = value, with an optional WHERE."""

    table: str
    assignments: tuple[tuple[str, object], ...]
    where: tuple[Predicate, ...]


@dataclass(frozen=True)
class DeleteStatement:
    """DELETE FROM table, with an optional WHERE."""

    table: str
    where: tuple[Predicate, ...]


@dataclass
class QueryResult:
    """What one SQL statement did.

    rows is filled only for SELECT. row_ids are the rows inserted, updated,
    deleted, or returned. affected is that count. plan says whether the
    statement scanned the table or used a hash index. rows_checked is how
    many rows that plan inspected.
    """

    kind: str
    rows: list[dict[str, object]]
    row_ids: list[int]
    affected: int
    plan: str
    rows_checked: int


def execute_sql(database, sql: str) -> QueryResult:
    """Parse sql and run it against database."""
    statement = parse_sql(sql)
    if isinstance(statement, SelectStatement):
        return _execute_select(database, statement)
    if isinstance(statement, InsertStatement):
        return _execute_insert(database, statement)
    if isinstance(statement, UpdateStatement):
        return _execute_update(database, statement)
    return _execute_delete(database, statement)


def parse_sql(sql: str) -> SelectStatement | InsertStatement | UpdateStatement | DeleteStatement:
    """Turn one SQL string into a statement object. Does not touch a table."""
    if not isinstance(sql, str):
        raise QueryError(f"SQL must be a string, got {type(sql).__name__}.")
    tokens = tokenize(sql)
    if not tokens:
        raise QueryError("SQL statement is empty.")
    return Parser(tokens).parse()


def tokenize(sql: str) -> list[Token]:
    """Split sql into tokens. Whitespace is skipped and is not returned."""
    tokens: list[Token] = []
    index = 0
    length = len(sql)
    while index < length:
        if sql[index].isspace():
            index += 1
            continue
        if sql.startswith("--", index):
            raise QueryError(
                f"SQL error at character {index}: comments are not supported."
            )
        if sql[index] == "'":
            token, index = _scan_string(sql, index)
            tokens.append(token)
            continue
        if sql[index].isdigit():
            token, index = _scan_number(sql, index)
            tokens.append(token)
            continue
        if sql[index].isalpha() or sql[index] == "_":
            token, index = _scan_word(sql, index)
            tokens.append(token)
            continue
        operator = _scan_operator(sql, index)
        if operator is not None:
            tokens.append(Token("OP", operator, operator, index))
            index += len(operator)
            continue
        if sql[index] in "(),*;":
            tokens.append(Token("PUNCT", sql[index], sql[index], index))
            index += 1
            continue
        raise QueryError(
            f"SQL error at character {index}: unexpected character {sql[index]!r}."
        )
    return tokens


class Parser:
    """Walk a token list and build one statement.

    position is the index of the next token. Each _expect method consumes
    a token or raises QueryError. Each _match method consumes a token only
    when it fits, and returns False otherwise.
    """

    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.position = 0

    def parse(self) -> SelectStatement | InsertStatement | UpdateStatement | DeleteStatement:
        token = self._peek()
        if token is None or token.kind != "WORD":
            raise QueryError(self._expected("a statement", token))
        keyword = token.text.upper()
        if keyword == "SELECT":
            return self._parse_select()
        if keyword == "INSERT":
            return self._parse_insert()
        if keyword == "UPDATE":
            return self._parse_update()
        if keyword == "DELETE":
            return self._parse_delete()
        raise QueryError(self._expected("SELECT, INSERT, UPDATE, or DELETE", token))

    def _parse_select(self) -> SelectStatement:
        self._expect_keyword("SELECT")
        columns = self._parse_select_list()
        self._expect_keyword("FROM")
        table = self._expect_identifier()
        where = self._parse_optional_where()
        self._finish()
        return SelectStatement(table, columns, where)

    def _parse_insert(self) -> InsertStatement:
        self._expect_keyword("INSERT")
        self._expect_keyword("INTO")
        table = self._expect_identifier()
        self._expect_punct("(")
        columns = self._parse_names()
        self._expect_punct(")")
        self._expect_keyword("VALUES")
        self._expect_punct("(")
        values = self._parse_values()
        self._expect_punct(")")
        self._finish()
        return InsertStatement(table, columns, values)

    def _parse_update(self) -> UpdateStatement:
        self._expect_keyword("UPDATE")
        table = self._expect_identifier()
        self._expect_keyword("SET")
        assignments = [self._parse_assignment()]
        while self._match_punct(","):
            assignments.append(self._parse_assignment())
        where = self._parse_optional_where()
        self._finish()
        return UpdateStatement(table, tuple(assignments), where)

    def _parse_delete(self) -> DeleteStatement:
        self._expect_keyword("DELETE")
        self._expect_keyword("FROM")
        table = self._expect_identifier()
        where = self._parse_optional_where()
        self._finish()
        return DeleteStatement(table, where)

    def _parse_select_list(self) -> tuple[str, ...] | None:
        if self._match_punct("*"):
            if self._match_punct(","):
                raise QueryError("SELECT * cannot be combined with other columns.")
            return None
        names = [self._expect_identifier()]
        while self._match_punct(","):
            if self._match_punct("*"):
                raise QueryError("SELECT * cannot be combined with other columns.")
            names.append(self._expect_identifier())
        return tuple(names)

    def _parse_names(self) -> tuple[str, ...]:
        names = [self._expect_identifier()]
        while self._match_punct(","):
            names.append(self._expect_identifier())
        return tuple(names)

    def _parse_values(self) -> tuple[object, ...]:
        values = [self._parse_literal()]
        while self._match_punct(","):
            values.append(self._parse_literal())
        return tuple(values)

    def _parse_assignment(self) -> tuple[str, object]:
        column = self._expect_identifier()
        self._expect_op("=")
        return column, self._parse_literal()

    def _parse_optional_where(self) -> tuple[Predicate, ...]:
        if not self._match_keyword("WHERE"):
            return ()
        predicates = [self._parse_comparison()]
        while self._match_keyword("AND"):
            predicates.append(self._parse_comparison())
        or_token = self._peek()
        if or_token is not None and or_token.kind == "WORD" and or_token.text.upper() == "OR":
            raise QueryError(
                f"SQL error at character {or_token.position}: OR is not supported. "
                "Combine conditions with AND, or run a second query."
            )
        return tuple(predicates)

    def _parse_comparison(self) -> Predicate:
        column = self._expect_identifier()
        op = self._expect_kind("OP", "a comparison operator")
        if op.text not in _COMPARISONS:
            raise QueryError(
                f"SQL error at character {op.position}: {op.text!r} is not a comparison."
            )
        return Predicate(column, op.text, self._parse_literal())

    def _parse_literal(self) -> object:
        if self._match_op("-"):
            number = self._expect_kind("NUMBER", "a number")
            return -number.value
        token = self._peek()
        if token is None:
            raise QueryError("SQL error: expected a value.")
        if token.kind == "NUMBER":
            self._advance()
            return token.value
        if token.kind == "STRING":
            self._advance()
            return token.value
        if token.kind == "WORD" and token.text.upper() == "NULL":
            self._advance()
            return None
        if token.kind == "WORD" and token.text.upper() == "TRUE":
            self._advance()
            return True
        if token.kind == "WORD" and token.text.upper() == "FALSE":
            self._advance()
            return False
        raise QueryError(self._expected("a value", token))

    def _finish(self) -> None:
        if self._match_punct(";"):
            extra = self._peek()
            if extra is not None:
                raise QueryError(
                    f"SQL error at character {extra.position}: "
                    "only one statement is supported."
                )
            return
        extra = self._peek()
        if extra is not None:
            raise QueryError(self._expected("the end of the statement", extra))

    def _expect_keyword(self, keyword: str) -> None:
        token = self._peek()
        if token is None or token.kind != "WORD" or token.text.upper() != keyword:
            raise QueryError(self._expected(keyword, token))
        self._advance()

    def _match_keyword(self, keyword: str) -> bool:
        token = self._peek()
        if token is not None and token.kind == "WORD" and token.text.upper() == keyword:
            self._advance()
            return True
        return False

    def _expect_identifier(self) -> str:
        token = self._peek()
        if token is None or token.kind != "WORD" or token.text.upper() in _KEYWORDS:
            raise QueryError(self._expected("a name", token))
        self._advance()
        return token.text

    def _expect_punct(self, mark: str) -> None:
        token = self._peek()
        if token is None or token.kind != "PUNCT" or token.text != mark:
            raise QueryError(self._expected(repr(mark), token))
        self._advance()

    def _match_punct(self, mark: str) -> bool:
        token = self._peek()
        if token is not None and token.kind == "PUNCT" and token.text == mark:
            self._advance()
            return True
        return False

    def _expect_op(self, mark: str) -> None:
        token = self._peek()
        if token is None or token.kind != "OP" or token.text != mark:
            raise QueryError(self._expected(repr(mark), token))
        self._advance()

    def _match_op(self, mark: str) -> bool:
        token = self._peek()
        if token is not None and token.kind == "OP" and token.text == mark:
            self._advance()
            return True
        return False

    def _expect_kind(self, kind: str, label: str) -> Token:
        token = self._peek()
        if token is None or token.kind != kind:
            raise QueryError(self._expected(label, token))
        self._advance()
        return token

    def _peek(self) -> Token | None:
        if self.position >= len(self.tokens):
            return None
        return self.tokens[self.position]

    def _advance(self) -> None:
        self.position += 1

    def _expected(self, label: str, token: Token | None) -> str:
        if token is None:
            return f"SQL error: expected {label}."
        message = (
            f"SQL error at character {token.position}: expected {label}, found {token.text!r}."
        )
        hint = _HINTS.get(token.text.upper()) if token.kind == "WORD" else None
        if hint:
            return f"{message} {hint}."
        return message


def _execute_select(database, statement: SelectStatement) -> QueryResult:
    table = database.get_table(statement.table)
    columns = None if statement.columns is None else _unique_columns(statement.columns)
    _require_columns(table, columns)
    row_ids, plan = _collect_ids(table, statement.where)
    rows = table.rows_by_id(row_ids, columns)
    return QueryResult(
        kind="select",
        rows=rows,
        row_ids=row_ids,
        affected=len(rows),
        plan=plan,
        rows_checked=table.checked,
    )


def _execute_insert(database, statement: InsertStatement) -> QueryResult:
    table = database.get_table(statement.table)
    if len(statement.columns) != len(statement.values):
        raise QueryError(
            f"INSERT lists {len(statement.columns)} columns "
            f"but {len(statement.values)} values."
        )
    _require_columns(table, _unique_columns(statement.columns))
    row = dict(zip(statement.columns, statement.values, strict=True))
    row_id = table.insert(row)
    return QueryResult(
        kind="insert",
        rows=[],
        row_ids=[row_id],
        affected=1,
        plan=f"Insert into {table.name}",
        rows_checked=0,
    )


def _execute_update(database, statement: UpdateStatement) -> QueryResult:
    table = database.get_table(statement.table)
    assignments: dict[str, object] = {}
    for column, value in statement.assignments:
        if column in assignments:
            raise QueryError(f"UPDATE sets {column!r} more than once.")
        _require_columns(table, (column,))
        assignments[column] = value
    row_ids, plan = _collect_ids(table, statement.where)
    affected = table.update_by_id(row_ids, assignments)
    return QueryResult(
        kind="update",
        rows=[],
        row_ids=row_ids,
        affected=affected,
        plan=plan,
        rows_checked=table.checked,
    )


def _execute_delete(database, statement: DeleteStatement) -> QueryResult:
    table = database.get_table(statement.table)
    row_ids, plan = _collect_ids(table, statement.where)
    affected = table.delete_by_id(row_ids)
    return QueryResult(
        kind="delete",
        rows=[],
        row_ids=row_ids,
        affected=affected,
        plan=plan,
        rows_checked=table.checked,
    )


def _collect_ids(table: Table, predicates: tuple[Predicate, ...]) -> tuple[list[int], str]:
    """Choose an index lookup or a full scan, then return matching row ids.

    The first equality whose column has a hash index is the lookup.
    Any remaining comparisons are checked only on those candidate rows.
    If no equality can use an index, every row is scanned.
    """
    for predicate in predicates:
        _require_columns(table, (predicate.column,))
    indexed = _first_indexed_equality(table, predicates)
    if indexed is None:
        if predicates:
            row_ids = table.matching_ids(lambda row: _row_matches(row, predicates))
        else:
            row_ids = table.matching_ids(None)
        return row_ids, f"Full table scan on {table.name}"

    row_ids = table.ids_for_value(indexed.column, indexed.value)
    rest = tuple(predicate for predicate in predicates if predicate is not indexed)
    if rest:
        row_ids = [
            row_id for row_id in row_ids if _row_matches(table.get(row_id), rest)
        ]
    return row_ids, _index_plan(table.name, indexed.column, len(rest))


def _first_indexed_equality(table: Table, predicates: tuple[Predicate, ...]) -> Predicate | None:
    for predicate in predicates:
        if predicate.op == "=" and table.has_index(predicate.column):
            return predicate
    return None


def _index_plan(table_name: str, column: str, extra: int) -> str:
    base = f"Index lookup on {table_name}.{column}"
    if extra == 0:
        return base
    noun = "condition" if extra == 1 else "conditions"
    return f"{base}, then check {extra} more {noun}"


def _row_matches(row: dict[str, object], predicates: tuple[Predicate, ...]) -> bool:
    return all(_compare(row[predicate.column], predicate.op, predicate.value) for predicate in predicates)


def _compare(left: object, op: str, right: object) -> bool:
    try:
        if op == "=":
            return left == right
        if op in ("!=", "<>"):
            return left != right
        if op == "<":
            return left < right
        if op == ">":
            return left > right
        if op == "<=":
            return left <= right
        if op == ">=":
            return left >= right
    except TypeError as exc:
        raise QueryError(
            f"cannot compare {left!r} ({type(left).__name__}) {op} "
            f"{right!r} ({type(right).__name__})."
        ) from exc
    raise QueryError(f"unsupported comparison {op!r}.")


def _unique_columns(columns: tuple[str, ...]) -> tuple[str, ...]:
    seen: set[str] = set()
    for column in columns:
        if column in seen:
            raise QueryError(f"column {column!r} is listed more than once.")
        seen.add(column)
    return columns


def _require_columns(table: Table, columns: tuple[str, ...] | None) -> None:
    if columns is None:
        return
    for column in columns:
        if column not in table.columns:
            known = ", ".join(table.columns)
            raise ColumnNotFoundError(
                f"{table.name} has no column {column!r}. Columns: {known}."
            )


def _scan_string(sql: str, index: int) -> tuple[Token, int]:
    start = index
    index += 1
    chars: list[str] = []
    length = len(sql)
    while index < length:
        if sql[index] == "'":
            if index + 1 < length and sql[index + 1] == "'":
                chars.append("'")
                index += 2
                continue
            text = "".join(chars)
            return Token("STRING", sql[start : index + 1], text, start), index + 1
        chars.append(sql[index])
        index += 1
    raise QueryError(f"SQL error at character {start}: string is missing its closing quote.")


def _scan_number(sql: str, index: int) -> tuple[Token, int]:
    start = index
    length = len(sql)
    while index < length and sql[index].isdigit():
        index += 1
    if index + 1 < length and sql[index] == "." and sql[index + 1].isdigit():
        index += 1
        while index < length and sql[index].isdigit():
            index += 1
        text = sql[start:index]
        return Token("NUMBER", text, float(text), start), index
    text = sql[start:index]
    return Token("NUMBER", text, int(text), start), index


def _scan_word(sql: str, index: int) -> tuple[Token, int]:
    start = index
    index += 1
    while index < len(sql) and (sql[index].isalnum() or sql[index] == "_"):
        index += 1
    text = sql[start:index]
    return Token("WORD", text, text, start), index


def _scan_operator(sql: str, index: int) -> str | None:
    pair = sql[index : index + 2]
    if pair in _TWO_CHAR_OPS:
        return pair
    if sql[index] in "=<>" or sql[index] == "-":
        return sql[index]
    return None
