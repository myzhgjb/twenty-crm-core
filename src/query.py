"""查询引擎：类 GraphQL 的轻量查询 DSL。

支持 select / filter / order / limit 四段，用 dict 表达，接近 GraphQL 的字段选择与过滤：
    {
        "select": ["name", "amount", "company.name"],
        "filter": {"amount": {"$gte": 50000}, "stage": "negotiation"},
        "order": {"field": "amount", "desc": True},
        "limit": 5,
    }
关联字段用点号（company.name）下钻，由 RecordStore.resolve_relation 解析。
"""

from __future__ import annotations

from typing import Any

from .store import RecordStore

# 支持的过滤操作符
OPERATORS = {"$eq", "$ne", "$gt", "$gte", "$lt", "$lte", "$contains", "$in"}


class QueryEngine:
    """对 RecordStore 执行声明式查询。"""

    def __init__(self, store: RecordStore):
        self.store = store

    def _field_value(self, row: dict[str, Any], expr: str) -> Any:
        """读取字段值，支持关联下钻 company.name。"""
        if "." in expr:
            field_name, sub = expr.split(".", 1)
            related = self.store.resolve_relation(row, field_name)
            return related.get(sub) if related else None
        return row.get(expr)

    @staticmethod
    def _compare(actual: Any, expected: Any) -> bool:
        """标量等值比较：数值相等也视为相等（3 == 3.0）。"""
        if actual == expected:
            return True
        if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
            return float(actual) == float(expected)
        return False

    def _match_op(self, actual: Any, op: str, expected: Any) -> bool:
        """执行单个过滤操作符。"""
        if op == "$eq":
            return self._compare(actual, expected)
        if op == "$ne":
            return not self._compare(actual, expected)
        if op == "$in":
            return any(self._compare(actual, item) for item in expected)
        if op == "$contains":
            return isinstance(actual, str) and str(expected) in actual
        if actual is None:
            return False
        try:
            if op == "$gt":
                return actual > expected
            if op == "$gte":
                return actual >= expected
            if op == "$lt":
                return actual < expected
            if op == "$lte":
                return actual <= expected
        except TypeError:
            return False
        return False

    def _match(self, row: dict[str, Any], filters: dict[str, Any]) -> bool:
        """一行记录是否命中全部过滤条件（条件之间为 AND）。"""
        for expr, expected in filters.items():
            actual = self._field_value(row, expr)
            if isinstance(expected, dict):
                for op, operand in expected.items():
                    if op not in OPERATORS:
                        raise ValueError(f"未知过滤操作符: {op}")
                    if not self._match_op(actual, op, operand):
                        return False
            elif not self._compare(actual, expected):
                return False
        return True

    def _project(self, row: dict[str, Any], select: list[str]) -> dict[str, Any]:
        """按 select 列表投影字段。"""
        if "*" in select:
            return dict(row)
        result: dict[str, Any] = {}
        for expr in select:
            if "." in expr:
                field_name, sub = expr.split(".", 1)
                related = self.store.resolve_relation(row, field_name)
                # 保留点号形式的 key（company.name），贴合 GraphQL 的别名习惯
                result[expr] = related.get(sub) if related else None
            elif expr in row:
                result[expr] = row[expr]
            else:
                result[expr] = None
        return result

    def execute(
        self, object_name: str, query: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """执行查询，返回记录列表。query 为空时返回全部记录。"""
        query = query or {}
        rows = self.store.list(object_name)

        filters = query.get("filter", {})
        if filters:
            rows = [row for row in rows if self._match(row, filters)]

        order = query.get("order")
        if order:
            if isinstance(order, str):
                field_name, desc = order, False
            elif isinstance(order, dict):
                field_name = order.get("field", "")
                desc = bool(order.get("desc", False))
            else:
                raise ValueError(f"order 格式非法: {order!r}")
            if not field_name:
                raise ValueError("order 必须指定 field")
            rows.sort(
                key=lambda r: (self._field_value(r, field_name) is None,
                               self._field_value(r, field_name)),
                reverse=desc,
            )

        limit = query.get("limit")
        if limit is not None:
            if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
                raise ValueError(f"limit 必须为非负整数，实际: {limit!r}")
            rows = rows[:limit]

        select = query.get("select")
        if select:
            if not isinstance(select, list):
                raise ValueError("select 必须是字段列表")
            rows = [self._project(row, select) for row in rows]
        return rows

    def count(self, object_name: str, filters: dict[str, Any] | None = None) -> int:
        """按过滤条件统计记录数，便于做漏斗/报表。"""
        return len(self.execute(object_name, {"filter": filters or {}}))
