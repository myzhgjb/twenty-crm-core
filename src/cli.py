"""CLI 演示入口：一条命令走通「定义对象 -> 建记录 -> 查询 -> AI 调 MCP -> 活动日志」。

用法：
  python -m src.cli demo    # 跑完整演示
"""

from __future__ import annotations

import sys

from .activity import ActivityLog
from .mcp import MCPServer
from .query import QueryEngine
from .schema import builtin_schemas
from .store import RecordStore


def demo() -> None:
    print("=" * 62)
    print("Twenty CRM mini - AI 原生 CRM 核心能力演示")
    print("=" * 62)

    # 1) 定义对象模型
    print("\n[1] 定义自定义对象（company / person / opportunity）")
    schemas = builtin_schemas()
    for name, schema in schemas.items():
        fields = ", ".join(
            f"{f.name}:{f.type}{'*' if f.required else ''}"
            for f in schema.fields.values()
        )
        print(f"  {name:<12} 字段 {len(schema.fields)} 个: {fields}")

    # 2) 建立业务记录（含关联）
    print("\n[2] 建立记录并建立关联关系")
    store = RecordStore(schemas)
    activity = ActivityLog()

    def create(object_name: str, data: dict) -> dict:
        rec = store.create(object_name, data)
        activity.record("create", object_name, rec["id"], str(data))
        return rec

    c1 = create("company", {"name": "星云科技", "industry": "SaaS", "employees": 120})
    c2 = create("company", {"name": "远航数据", "industry": "大数据", "employees": 80})
    p1 = create(
        "person",
        {"name": "林晓", "email": "linxiao@xingyun.com", "company": c1["id"], "title": "采购总监"},
    )
    p2 = create(
        "person",
        {"name": "陈铮", "email": "chenzheng@yuanhang.com", "company": c2["id"], "title": "CTO"},
    )
    create(
        "opportunity",
        {
            "name": "星云科技-年度订阅",
            "amount": 120000.0,
            "stage": "negotiation",
            "company": c1["id"],
            "owner": p1["id"],
            "close_date": "2026-12-20",
        },
    )
    create(
        "opportunity",
        {
            "name": "远航数据-私有化部署",
            "amount": 280000.0,
            "stage": "proposal",
            "company": c2["id"],
            "owner": p2["id"],
            "close_date": "2026-11-30",
        },
    )
    create(
        "opportunity",
        {
            "name": "星云科技-增购席位",
            "amount": 45000.0,
            "stage": "prospecting",
            "company": c1["id"],
            "owner": p1["id"],
        },
    )
    print(f"  已建 {len(store.list('company'))} 家公司 / {len(store.list('person'))} 个联系人 / "
          f"{len(store.list('opportunity'))} 个商机")

    # 3) 用查询引擎查商机（含关联下钻）
    print("\n[3] 查询商机：过滤 + 排序 + 关联下钻")
    qe = QueryEngine(store)
    rows = qe.execute(
        "opportunity",
        {
            "select": ["name", "amount", "stage", "company.name", "owner.name"],
            "filter": {"amount": {"$gte": 50000}},
            "order": {"field": "amount", "desc": True},
            "limit": 5,
        },
    )
    print("  条件: amount >= 50000, 按金额降序, 取公司名与负责人")
    for row in rows:
        print(f"    {row['name']:<20} ￥{row['amount']:>9.0f}  "
              f"{row['stage']:<12} 客户={row['company.name']} 负责人={row['owner.name']}")

    # 4) AI 通过 MCP 发现工具并调用
    print("\n[4] AI Agent 通过 MCP 发现并调用工具")
    mcp = MCPServer(store, qe, activity)
    tools = mcp.list_tools()
    print(f"  发现 {len(tools)} 个工具:")
    for tool in tools:
        required = ",".join(tool["inputSchema"]["required"]) or "无"
        print(f"    {tool['name']:<18} 必填参数: {required}")
        print(f"      {tool['description']}")

    print("\n  AI 决策: 调用 query_records 查看谈判中的商机")
    r1 = mcp.call_tool(
        "query_records",
        {
            "object_name": "opportunity",
            "query": {"filter": {"stage": "negotiation"}, "select": ["name", "amount"]},
        },
    )
    print(f"  工具返回: {r1['result']}")

    print("\n  AI 决策: 调用 create_record 新建一条跟进商机")
    r2 = mcp.call_tool(
        "create_record",
        {
            "object_name": "opportunity",
            "data": {
                "name": "星云科技-数据分析模块",
                "amount": 68000.0,
                "stage": "prospecting",
                "company": c1["id"],
                "owner": p1["id"],
            },
        },
    )
    print(f"  工具返回: id={r2['result']['id']}, ok={r2['ok']}")

    print("\n  AI 决策: 故意传错参数，观察 schema 校验")
    try:
        mcp.call_tool("create_record", {"object_name": "opportunity", "data": "不是dict"})
    except ValueError as exc:
        print(f"  已拦截: {exc}")
        activity.record("tool_error", "mcp", "create_record", str(exc))

    # 5) 活动日志
    print("\n[5] 活动日志（timeline）")
    for line in activity.timeline():
        print(f"  {line}")
    print(f"\n活动统计: {activity.counts()}")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "demo"
    if cmd == "demo":
        demo()
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
