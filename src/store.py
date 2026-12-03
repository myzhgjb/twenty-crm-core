"""记录存储：CRUD + 关联查询 + 唯一性校验。

RecordStore 是 CRM 的数据层，所有写入都经过 schema 校验；
关联字段保存目标记录的 id，读取时通过 enrich() 展开成可读的关联对象。
"""

from __future__ import annotations

import itertools
from typing import Any

from .schema import ObjectSchema


class RecordStore:
    """内存记录仓库，按对象名分区存储。"""

    def __init__(self, schemas: dict[str, ObjectSchema]):
        self.schemas = schemas
        self._records: dict[str, dict[str, dict[str, Any]]] = {
            name: {} for name in schemas
        }
        self._ids = itertools.count(1)

    def _schema(self, object_name: str) -> ObjectSchema:
        if object_name not in self.schemas:
            raise ValueError(f"未定义对象: {object_name}")
        return self.schemas[object_name]

    def _next_id(self, object_name: str) -> str:
        # id 形如 company-1 / opportunity-3，便于演示阅读
        return f"{object_name}-{next(self._ids)}"

    def _check_unique(self, object_name: str, data: dict[str, Any]) -> None:
        """唯一性校验：同一对象的 unique 字段不允许重复。"""
        schema = self._schema(object_name)
        for field_name in schema.unique_fields():
            if field_name not in data:
                continue
            new_value = data[field_name]
            for record in self._records[object_name].values():
                if record.get(field_name) == new_value:
                    raise ValueError(
                        f"{object_name}.{field_name} 唯一性冲突: {new_value!r}"
                    )

    def _check_relations(self, object_name: str, data: dict[str, Any]) -> None:
        """关联完整性校验：relation 字段必须指向已存在的记录。"""
        schema = self._schema(object_name)
        for name, fdef in schema.fields.items():
            if fdef.type != "relation" or name not in data:
                continue
            target = data[name]
            if target not in self._records.get(fdef.relation, {}):
                raise ValueError(
                    f"{object_name}.{name} 关联不存在: {target} (对象 {fdef.relation})"
                )

    def create(self, object_name: str, data: dict[str, Any]) -> dict[str, Any]:
        """新建记录：校验 -> 唯一性 -> 关联 -> 落库。"""
        schema = self._schema(object_name)
        cleaned = schema.validate(data)
        self._check_unique(object_name, cleaned)
        self._check_relations(object_name, cleaned)
        record_id = self._next_id(object_name)
        record = {"id": record_id, **cleaned}
        self._records[object_name][record_id] = record
        return dict(record)

    def get(self, object_name: str, record_id: str) -> dict[str, Any]:
        """按 id 读取记录，不存在时抛出 KeyError。"""
        self._schema(object_name)
        if record_id not in self._records[object_name]:
            raise KeyError(f"{object_name} 记录不存在: {record_id}")
        return dict(self._records[object_name][record_id])

    def update(
        self, object_name: str, record_id: str, changes: dict[str, Any]
    ) -> dict[str, Any]:
        """局部更新：合并变更后重新走完整校验。"""
        old = self.get(object_name, record_id)
        merged = {**old, "id": None}
        merged.pop("id")
        merged.update(changes)
        cleaned = self._schema(object_name).validate(merged)
        # 唯一性校验时排除自身
        for field_name in self._schema(object_name).unique_fields():
            if field_name not in cleaned:
                continue
            for rid, record in self._records[object_name].items():
                if rid != record_id and record.get(field_name) == cleaned[field_name]:
                    raise ValueError(
                        f"{object_name}.{field_name} 唯一性冲突: {cleaned[field_name]!r}"
                    )
        self._check_relations(object_name, cleaned)
        updated = {"id": record_id, **cleaned}
        self._records[object_name][record_id] = updated
        return dict(updated)

    def delete(self, object_name: str, record_id: str) -> bool:
        """删除记录，返回是否确实删除了记录。"""
        self.get(object_name, record_id)
        del self._records[object_name][record_id]
        return True

    def list(self, object_name: str) -> list[dict[str, Any]]:
        """列出对象的全部记录（复制，避免外部修改内部状态）。"""
        self._schema(object_name)
        return [dict(r) for r in self._records[object_name].values()]

    def resolve_relation(self, record: dict[str, Any], field_name: str) -> dict | None:
        """把一个关联字段解析成关联记录（关联查询的核心）。"""
        object_name = self._object_of(record)
        fdef = self.schemas[object_name].fields.get(field_name)
        if fdef is None or fdef.type != "relation":
            return None
        target_id = record.get(field_name)
        if not target_id:
            return None
        return dict(self._records[fdef.relation].get(target_id, {}))

    @staticmethod
    def _object_of(record: dict[str, Any]) -> str:
        """从 id 前缀推断对象名（id 形如 opportunity-3）。"""
        return str(record.get("id", "")).rsplit("-", 1)[0]

    def enrich(self, record: dict[str, Any], fields: list[str]) -> dict[str, Any]:
        """展开 select 中包含的关联字段，例如 company.name / owner.email。

        fields 里出现 "company.name" 时，把 company 字段替换为关联记录的 name 值；
        仅出现 "company" 时，替换为关联记录的可读字典。
        """
        result = dict(record)
        object_name = self._object_of(record)
        schema = self._schema(object_name)
        for expr in fields:
            if "." not in expr:
                continue
            field_name, sub = expr.split(".", 1)
            fdef = schema.fields.get(field_name)
            if fdef is None or fdef.type != "relation":
                continue
            target_id = record.get(field_name)
            target = self._records[fdef.relation].get(target_id) if target_id else None
            if target is None:
                result[field_name] = None
                continue
            result[field_name] = target.get(sub)
        return result
