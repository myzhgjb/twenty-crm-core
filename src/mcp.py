"""MCP Server：把 CRM 能力注册成 AI Agent 可发现、可调用的工具。

对应 Model Context Protocol 的核心交互：
1. list_tools() 返回工具名 / 描述 / 输入 schema，让大模型「看见」能力
2. call_tool() 按 schema 校验入参后执行，并把结果回传给大模型

这样 AI 不需要知道 CRM 内部 API，只要会读工具描述就能操作业务数据。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .activity import ActivityLog
from .query import QueryEngine
from .store import RecordStore

# 输入 schema 中的类型标识 -> Python 类型
TYPE_MAP: dict[str, type | tuple[type, ...]] = {
    "string": str,
    "dict": dict,
    "list": list,
    "int": int,
    "float": (int, float),
    "bool": bool,
}


@dataclass
class Tool:
    """一个可被调用的 MCP 工具。"""

    name: str
    description: str
    input_schema: dict[str, dict[str, Any]]
    handler: Callable[..., Any]

    def describe(self) -> dict[str, Any]:
        """生成给大模型看的工具描述（不含执行函数）。"""
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": {
                "type": "object",
                "properties": {
                    k: {key: val for key, val in spec.items() if key != "required"}
                    for k, spec in self.input_schema.items()
                },
                "required": [
                    k for k, spec in self.input_schema.items() if spec.get("required")
                ],
            },
        }


class MCPServer:
    """轻量 MCP 工具服务器。"""

    def __init__(self, store: RecordStore, query: QueryEngine, activity: ActivityLog):
        self.store = store
        self.query = query
        self.activity = activity
        self._tools: dict[str, Tool] = {}
        self._register_builtins()

    def register(
        self,
        name: str,
        description: str,
        input_schema: dict[str, dict[str, Any]],
        handler: Callable[..., Any],
    ) -> None:
        """注册一个工具，重复名称直接拒绝。"""
        if name in self._tools:
            raise ValueError(f"工具已存在: {name}")
        self._tools[name] = Tool(name, description, input_schema, handler)

    def list_tools(self) -> list[dict[str, Any]]:
        """AI 发现入口：列出全部可用工具及其参数 schema。"""
        return [tool.describe() for tool in self._tools.values()]

    @staticmethod
    def _type_ok(value: Any, type_name: str) -> bool:
        """按 schema 校验参数类型。"""
        expected = TYPE_MAP.get(type_name)
        if expected is None:
            raise ValueError(f"未知参数类型: {type_name}")
        if expected is int and isinstance(value, bool):
            return False
        if expected is bool and not isinstance(value, bool):
            return False
        return isinstance(value, expected)

    def call_tool(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """调用工具：校验参数 -> 执行 -> 记录活动 -> 包装结果。"""
        arguments = arguments or {}
        if name not in self._tools:
            raise KeyError(f"工具不存在: {name}")
        tool = self._tools[name]

        unknown = set(arguments) - set(tool.input_schema)
        if unknown:
            raise ValueError(f"工具 {name} 收到未知参数: {sorted(unknown)}")

        checked: dict[str, Any] = {}
        for param, spec in tool.input_schema.items():
            if param in arguments:
                value = arguments[param]
            elif spec.get("required"):
                raise ValueError(f"工具 {name} 缺少必填参数: {param}")
            else:
                continue
            if not self._type_ok(value, spec["type"]):
                raise ValueError(
                    f"工具 {name} 参数 {param} 类型应为 {spec['type']}，实际 {type(value).__name__}"
                )
            checked[param] = value

        result = tool.handler(**checked)
        self.activity.record("tool_call", "mcp", name, f"参数 {checked}")
        return {"tool": name, "ok": True, "result": result}

    def _register_builtins(self) -> None:
        """注册内置 CRM 工具集。"""

        def describe_objects() -> dict:
            return {n: s.describe() for n, s in self.store.schemas.items()}

        def create_record(object_name: str, data: dict) -> dict:
            rec = self.store.create(object_name, data)
            self.activity.record("create", object_name, rec["id"], str(data))
            return rec

        def get_record(object_name: str, record_id: str) -> dict:
            return self.store.get(object_name, record_id)

        def update_record(object_name: str, record_id: str, data: dict) -> dict:
            rec = self.store.update(object_name, record_id, data)
            self.activity.record("update", object_name, record_id, str(data))
            return rec

        def delete_record(object_name: str, record_id: str) -> bool:
            ok = self.store.delete(object_name, record_id)
            self.activity.record("delete", object_name, record_id, "已删除")
            return ok

        def query_records(object_name: str, query: dict | None = None) -> list:
            rows = self.query.execute(object_name, query)
            self.activity.record("query", object_name, "*", f"命中 {len(rows)} 条")
            return rows

        def activity_timeline(limit: int = 20) -> list[str]:
            return self.activity.timeline()[-limit:]

        self.register(
            "describe_objects",
            "列出 CRM 中所有自定义对象及其字段定义",
            {},
            describe_objects,
        )
        self.register(
            "create_record",
            "在指定对象中新建一条记录，自动做必填/唯一/关联校验",
            {
                "object_name": {"type": "string", "required": True},
                "data": {"type": "dict", "required": True},
            },
            create_record,
        )
        self.register(
            "get_record",
            "按对象名和记录 id 读取一条记录",
            {
                "object_name": {"type": "string", "required": True},
                "record_id": {"type": "string", "required": True},
            },
            get_record,
        )
        self.register(
            "update_record",
            "局部更新一条记录的字段",
            {
                "object_name": {"type": "string", "required": True},
                "record_id": {"type": "string", "required": True},
                "data": {"type": "dict", "required": True},
            },
            update_record,
        )
        self.register(
            "delete_record",
            "按 id 删除一条记录",
            {
                "object_name": {"type": "string", "required": True},
                "record_id": {"type": "string", "required": True},
            },
            delete_record,
        )
        self.register(
            "query_records",
            "用 select/filter/order/limit 查询记录，支持关联字段下钻",
            {
                "object_name": {"type": "string", "required": True},
                "query": {"type": "dict", "required": False},
            },
            query_records,
        )
        self.register(
            "activity_timeline",
            "查看最近的活动日志，用于审计 AI 的每一次操作",
            {"limit": {"type": "int", "required": False}},
            activity_timeline,
        )
