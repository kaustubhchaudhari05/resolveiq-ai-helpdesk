"""pgvector's `vector` column without the pgvector Python package (which needs
numpy). Values travel in pgvector's text form, '[0.1,0.2,…]', with explicit casts,
so the driver only ever handles text."""

import math
from collections.abc import Callable, Sequence
from typing import Any

from sqlalchemy import Text, cast, type_coerce
from sqlalchemy.engine import Dialect
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.types import UserDefinedType


def to_pgvector_text(values: Sequence[float]) -> str:
    if not values:
        raise ValueError("a vector needs at least one dimension")
    parts: list[str] = []
    for value in values:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("vector values must be finite")
        parts.append(repr(number))
    return "[" + ",".join(parts) + "]"


def from_pgvector_text(text: str) -> tuple[float, ...]:
    inner = text.strip()
    if not (inner.startswith("[") and inner.endswith("]")):
        raise ValueError("not a pgvector value")
    inner = inner[1:-1].strip()
    return tuple(float(part) for part in inner.split(",")) if inner else ()


class Vector(UserDefinedType[tuple[float, ...]]):
    """A `vector` column of any dimension (dimensions are checked by the caller:
    vectors are only compared with vectors of the same embedding model)."""

    cache_ok = True

    def get_col_spec(self, **_: Any) -> str:
        return "vector"

    def bind_expression(self, bindvalue: Any) -> ColumnElement[Any]:
        # text parameter → vector, via pgvector's input function
        return cast(cast(bindvalue, Text), self)

    def column_expression(self, colexpr: Any) -> ColumnElement[Any]:
        # Read as text; type_coerce keeps this type, so result_processor parses it.
        return type_coerce(cast(colexpr, Text), self)

    def bind_processor(self, dialect: Dialect) -> Callable[[Any], str | None]:
        def process(value: Sequence[float] | None) -> str | None:
            return None if value is None else to_pgvector_text(value)

        return process

    def result_processor(
        self, dialect: Dialect, coltype: object
    ) -> Callable[[Any], tuple[float, ...] | None]:
        def process(value: str | None) -> tuple[float, ...] | None:
            return None if value is None else from_pgvector_text(value)

        return process
