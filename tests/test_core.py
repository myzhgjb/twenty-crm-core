"""Twenty CRM mini 单元测试：schema / CRUD / 关联 / 查询 / MCP / 活动日志。

运行：python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.activity import ActivityLog  # noqa: E402
from src.mcp import MCPServer  # noqa: E402
from src.query import QueryEngine  # noqa: E402
from src.schema import FieldDef, ObjectSchema, builtin_schemas  # noqa: E402
from src.store import RecordStore  # noqa: E402


def make_store() -> tuple[RecordStore, dict]:
    """构造带种子数据的 store，供多个测试类复用。"""
    schemas = builtin_schemas()
    store = RecordStore(schemas)
    c1 = store.create("company", {"name": "星云科技", "industry": "SaaS", "employees": 120})
    c2 = store.create("company", {"name": "远航数据", "industry": "大数据"})
    p1 = store.create("person", {"name": "林晓", "email": "lin@xingyun.com", "company": c1["id"]})
    store.create(
        "opportunity",
        {
            "name": "年度订阅",
            "amount": 120000.0,
            "stage": "negotiation",
            "company": c1["id"],
            "owner": p1["id"],
        },
    )
    store.create(
        "opportunity",
        {
            "name": "私有化部署",
            "amount": 280000.0,
            "stage": "proposal",
            "company": c2["id"],
        },
    )
    store.create(
        "opportunity",
        {"name": "增购席位", "amount": 45000.0, "stage": "prospecting", "company": c1["id"]},
    )
    return store, {"c1": c1, "c2": c2, "p1": p1}


class TestSchema(unittest.TestCase):
    def test_required_and_default(self):
        schema = builtin_schemas()["opportunity"]
        cleaned = schema.validate({"name": "新商机", "amount": 1000})
        self.assertEqual(cleaned["stage"], "prospecting")
        self.assertEqual(cleaned["close_date"], "2026-12-31")
        with self.assertRaises(ValueError):
            schema.validate({"amount": 1000})  # 缺 name

    def test_unknown_field_rejected(self):
        schema = builtin_schemas()["company"]
        with self.assertRaises(ValueError):
            schema.validate({"name": "A", "not_defined": 1})

    def test_type_check(self):
        schema = builtin_schemas()["company"]
        with self.assertRaises(ValueError):
            schema.validate({"name": "A", "employees": "many"})
        with self.assertRaises(ValueError):
            schema.validate({"name": "A", "employees": True})

    def test_relation_field_must_declare_target(self):
        with self.assertRaises(ValueError):
            FieldDef(name="boss", type="relation")

    def test_describe(self):
        desc = builtin_schemas()["company"].describe()
        self.assertEqual(desc["object"], "company")
        self.assertEqual(len(desc["fields"]), 3)


class TestStore(unittest.TestCase):
    def setUp(self):
        self.store, self.refs = make_store()

    def test_crud(self):
        rec = self.store.create("company", {"name": "新公司"})
        self.assertTrue(rec["id"].startswith("company-"))
        self.assertEqual(self.store.get("company", rec["id"])["name"], "新公司")
        updated = self.store.update("company", rec["id"], {"industry": "AI"})
        self.assertEqual(updated["industry"], "AI")
        self.assertTrue(self.store.delete("company", rec["id"]))
        with self.assertRaises(KeyError):
            self.store.get("company", rec["id"])

    def test_unique_conflict(self):
        with self.assertRaises(ValueError):
            self.store.create("company", {"name": "星云科技"})  # 重名

    def test_relation_validation(self):
        with self.assertRaises(ValueError):
            self.store.create(
                "person",
                {"name": "张三", "email": "z@x.com", "company": "company-999"},
            )

    def test_relation_query(self):
        opp = self.store.list("opportunity")[0]
        company = self.store.resolve_relation(opp, "company")
        self.assertEqual(company["name"], "星云科技")
        enriched = self.store.enrich(opp, ["company.name"])
        self.assertEqual(enriched["company"], "星云科技")

    def test_undefined_object(self):
        with self.assertRaises(ValueError):
            self.store.create("unknown", {"name": "x"})


class TestQuery(unittest.TestCase):
    def setUp(self):
        self.store, _ = make_store()
        self.qe = QueryEngine(self.store)

    def test_filter_operators(self):
        rows = self.qe.execute("opportunity", {"filter": {"amount": {"$gte": 100000}}})
        self.assertEqual(len(rows), 2)
        rows = self.qe.execute("opportunity", {"filter": {"stage": {"$in": ["proposal", "prospecting"]}}})
        self.assertEqual(len(rows), 2)
        rows = self.qe.execute("opportunity", {"filter": {"name": {"$contains": "私有"}}})
        self.assertEqual(len(rows), 1)

    def test_order_and_limit(self):
        rows = self.qe.execute(
            "opportunity", {"select": ["amount"], "order": {"field": "amount", "desc": True}, "limit": 2}
        )
        self.assertEqual([r["amount"] for r in rows], [280000.0, 120000.0])

    def test_select_relation_drilldown(self):
        rows = self.qe.execute(
            "opportunity",
            {"select": ["name", "company.name", "owner.name"], "filter": {"stage": "negotiation"}},
        )
        self.assertEqual(rows[0]["company.name"], "星云科技")
        self.assertEqual(rows[0]["owner.name"], "林晓")

    def test_unknown_operator(self):
        with self.assertRaises(ValueError):
            self.qe.execute("opportunity", {"filter": {"amount": {"$regex": "x"}}})

    def test_count(self):
        self.assertEqual(self.qe.count("opportunity"), 3)
        self.assertEqual(self.qe.count("opportunity", {"stage": "proposal"}), 1)


class TestMCP(unittest.TestCase):
    def setUp(self):
        self.store, self.refs = make_store()
        self.activity = ActivityLog()
        self.mcp = MCPServer(self.store, QueryEngine(self.store), self.activity)

    def test_discover_tools(self):
        tools = self.mcp.list_tools()
        names = [t["name"] for t in tools]
        self.assertIn("create_record", names)
        self.assertIn("query_records", names)
        self.assertEqual(len(tools), 7)
        create = next(t for t in tools if t["name"] == "create_record")
        self.assertEqual(create["inputSchema"]["required"], ["object_name", "data"])

    def test_call_tool_create(self):
        result = self.mcp.call_tool(
            "create_record",
            {
                "object_name": "opportunity",
                "data": {"name": "MCP 商机", "amount": 999.0, "company": self.refs["c1"]["id"]},
            },
        )
        self.assertTrue(result["ok"])
        self.assertTrue(result["result"]["id"].startswith("opportunity-"))

    def test_call_tool_query(self):
        result = self.mcp.call_tool(
            "query_records",
            {"object_name": "opportunity", "query": {"filter": {"stage": "proposal"}}},
        )
        self.assertEqual(len(result["result"]), 1)

    def test_call_tool_validation(self):
        with self.assertRaises(ValueError):
            self.mcp.call_tool("create_record", {"object_name": "opportunity"})  # 缺 data
        with self.assertRaises(ValueError):
            self.mcp.call_tool("create_record", {"object_name": 123, "data": {}})  # 类型错
        with self.assertRaises(ValueError):
            self.mcp.call_tool("create_record", {"object_name": "company", "data": {}, "extra": 1})

    def test_unknown_tool(self):
        with self.assertRaises(KeyError):
            self.mcp.call_tool("not_exist", {})

    def test_tool_call_logged(self):
        self.mcp.call_tool("describe_objects", {})
        actions = [a.action for a in self.activity.records]
        self.assertIn("tool_call", actions)
        self.assertEqual(self.activity.records[-1].record_id, "describe_objects")


class TestActivity(unittest.TestCase):
    def test_activity_log(self):
        log = ActivityLog()
        log.record("create", "company", "company-1", "建公司")
        log.record("update", "company", "company-1", "改行业")
        log.record("create", "person", "person-2", "建联系人")
        self.assertEqual(len(log.for_record("company-1")), 2)
        self.assertEqual(log.counts(), {"create": 2, "update": 1})
        self.assertIn("#01", log.timeline()[0])


if __name__ == "__main__":
    unittest.main()
