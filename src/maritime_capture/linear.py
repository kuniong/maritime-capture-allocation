"""Sparse linear-program assembly with explicit variable bounds and cost terms."""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
from scipy.sparse import csc_matrix, coo_matrix


COST_KEYS = (
    "stock", "regen_capacity", "shore_lean_capacity", "shore_rich_capacity",
    "exchange_capacity", "capture", "regen", "loading", "unloading",
    "holding", "makeup", "disposal",
)

Term = tuple[int, float]
Row = tuple[dict[int, float], float]


class LinearProgram:
    """Collect sparse rows before constructing SciPy matrices.

    Flows and states use nonnegative bounds unless a different lower bound is
    supplied. Repeated coefficients in a row are summed, including coefficients
    on variables that appear in both a stock and a completion expression.
    """

    def __init__(self) -> None:
        self.names: list[str] = []
        self.bounds: list[tuple[float, float | None]] = []
        self.equalities: list[Row] = []
        self.inequalities: list[Row] = []
        self.costs: dict[str, dict[int, float]] = {key: {} for key in COST_KEYS}

    def variable(
        self, name: str, lower: float = 0.0, upper: float | None = None,
    ) -> int:
        index = len(self.names)
        self.names.append(name)
        self.bounds.append((lower, upper))
        return index

    def add(self, kind: str, terms: Iterable[Term], rhs: float) -> None:
        if kind not in ("eq", "ub"):
            raise ValueError("A row must be an equality ('eq') or upper bound ('ub')")
        coefficients: dict[int, float] = {}
        for index, value in terms:
            coefficients[index] = coefficients.get(index, 0.0) + float(value)
        rows = self.equalities if kind == "eq" else self.inequalities
        rows.append((coefficients, float(rhs)))

    def charge(self, component: str, index: int, coefficient: float) -> None:
        terms = self.costs[component]
        terms[index] = terms.get(index, 0.0) + coefficient

    def matrix(self, rows: list[Row]) -> tuple[csc_matrix, np.ndarray]:
        row_indices: list[int] = []
        column_indices: list[int] = []
        values: list[float] = []
        rhs: list[float] = []
        for row_index, (terms, bound) in enumerate(rows):
            for column_index, value in terms.items():
                row_indices.append(row_index)
                column_indices.append(column_index)
                values.append(value)
            rhs.append(bound)
        matrix = coo_matrix(
            (values, (row_indices, column_indices)),
            shape=(len(rows), len(self.names)),
        ).tocsc()
        return matrix, np.asarray(rhs, dtype=float)

    def cost_vector(self) -> np.ndarray:
        vector = np.zeros(len(self.names))
        for component in self.costs.values():
            for index, coefficient in component.items():
                vector[index] += coefficient
        return vector
