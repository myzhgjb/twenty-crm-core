"""对象模型定义：自定义对象 = 字段集合 + 校验规则。

对应 Twenty CRM 的核心卖点——「自定义对象 / 自定义字段」：不改数据库表结构，
用一份 schema 就能定义 company / person / opportunity 等业务对象，
字段可声明类型、必填、唯一与关联关系。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# 支持的字段类型。relation 型字段的取值必须是目标对象的一条记录 id。
FIELD_TYPES = {"text", "int", "float", "bool", "date", "relation"}

# 日期字段格式：YYYY-MM-DD
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass
class FieldDef:
    """单个字段的定义（name / type / required / relation）。"""

    name: str
    type: str = "text"
    required: bool = False
    unique: bool = False
    # type 为 relation 时，指向的目标对象名，例如 "company"
    relation: str = ""
    default: Any = None

    def __post_init__(self) -> None:
        if self.type not in FIELD_TYPES:
            raise ValueError(
                f"字段 {self.name} 类型非法: {self.type}，可选 {sorted(FIELD_TYPES)}"
            )
        if self.type == "relation" and not self.relation:
            raise ValueError(f"关联字段 {self.name} 必须声明 relation 目标对象")


@dataclass
class ObjectSchema:
    """一个自定义对象的结构定义。"""

    name: str
    fields: dict[str, FieldDef] = field(default_factory=dict)

    def add_field(self, name: str, type: str = "text", **kwargs) -> "ObjectSchema":
        """链式添加字段，便于声明式构建对象模型。"""
        if name in self.fields:
            raise ValueError(f"{self.name} 中字段 {name} 已存在")
        self.fields[name] = FieldDef(name=name, type=type, **kwargs)
        return self

    def unique_fields(self) -> list[str]:
        """返回参与唯一性校验的字段名列表。"""
        return [name for name, f in self.fields.items() if f.unique]

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        """校验并清洗一条记录：处理默认值、必填、未知字段与类型。

        返回清洗后的字段字典（不含系统字段 id）。
        """
        if not isinstance(data, dict):
            raise ValueError(f"{self.name} 的记录必须是 dict")

        unknown = set(data) - set(self.fields)
        if unknown:
            raise ValueError(f"{self.name} 存在未定义字段: {sorted(unknown)}")

        cleaned: dict[str, Any] = {}
        for name, fdef in self.fields.items():
            value = data.get(name, fdef.default)
            if value is None:
                if fdef.required:
                    raise ValueError(f"{self.name}.{name} 为必填字段")
                continue
            if not self._check_type(value, fdef):
                raise ValueError(
                    f"{self.name}.{name} 类型不符: 期望 {fdef.type}，实际 {value!r}"
                )
            cleaned[name] = value
        return cleaned

    @staticmethod
    def _check_type(value: Any, fdef: FieldDef) -> bool:
        """按字段类型检查取值是否合法。"""
        t = fdef.type
        if t == "text":
            return isinstance(value, str)
        if t == "int":
            return isinstance(value, int) and not isinstance(value, bool)
        if t == "float":
            return isinstance(value, (int, float)) and not isinstance(value, bool)
        if t == "bool":
            return isinstance(value, bool)
        if t == "date":
            return isinstance(value, str) and bool(_DATE_RE.match(value))
        if t == "relation":
            return isinstance(value, str) and bool(value)
        return False

    def describe(self) -> dict:
        """输出可供 AI/前端消费的 schema 描述。"""
        return {
            "object": self.name,
            "fields": [
                {
                    "name": f.name,
                    "type": f.type,
                    "required": f.required,
                    "unique": f.unique,
                    "relation": f.relation,
                }
                for f in self.fields.values()
            ],
        }


def builtin_schemas() -> dict[str, ObjectSchema]:
    """构建三个内置业务对象：公司 / 联系人 / 商机。

    这是 Twenty CRM 默认数据模型的精简版，展示自定义对象如何声明关联关系。
    """
    company = ObjectSchema("company")
    company.add_field("name", "text", required=True, unique=True)
    company.add_field("industry", "text", default="未分类")
    company.add_field("employees", "int", default=0)

    person = ObjectSchema("person")
    person.add_field("name", "text", required=True)
    person.add_field("email", "text", required=True, unique=True)
    person.add_field("company", "relation", relation="company")
    person.add_field("title", "text", default="")

    opportunity = ObjectSchema("opportunity")
    opportunity.add_field("name", "text", required=True)
    opportunity.add_field("amount", "float", required=True)
    opportunity.add_field("stage", "text", default="prospecting")
    opportunity.add_field("company", "relation", relation="company")
    opportunity.add_field("owner", "relation", relation="person")
    opportunity.add_field("close_date", "date", default="2026-12-31")

    return {
        "company": company,
        "person": person,
        "opportunity": opportunity,
    }
