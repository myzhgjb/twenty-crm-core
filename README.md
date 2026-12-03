# Twenty CRM mini — AI 原生 CRM（核心功能精简实现）

> 用 Python 标准库复刻 Twenty CRM 的四项核心能力：**自定义对象模型 / 类 GraphQL 查询 / MCP 工具暴露 / 活动日志**。零第三方依赖，开箱即跑。

本项目是「AI 企业提效开源项目拆解」系列之一。它不追求复刻原项目的全部功能，而是把最值得学习的架构内核抽出来，做成一个人人能读懂、能运行、能改的完整实现。

## 一、它解决什么问题

Twenty CRM 是 AI 原生 CRM 的代表：数据模型可自定义、查询灵活、能力可被 AI 直接调用。对应到本项目：

| 痛点 | 本项目的解法 |
| --- | --- |
| 业务对象写死在代码里，改一次发一次版 | `ObjectSchema` 声明式定义字段、类型、必填、唯一、关联 |
| 客户/联系人/商机之间查起来麻烦 | `RecordStore` 统一 CRUD + 关联完整性校验 + 关联展开 |
| 前端要什么数据就得新写一个接口 | `QueryEngine` 提供 select / filter / order / limit 查询 DSL |
| AI 不知道系统能干什么，没法自动操作 | `MCPServer` 把能力注册成 tools，AI 先发现再调用 |
| AI 改了数据无法追溯 | `ActivityLog` 记录每次变更与工具调用，支持审计 |

## 二、核心架构

```
  自定义对象 schema                     AI Agent
        │                                  │
        ▼                     list_tools()  │  call_tool()
  ┌──────────────┐                          ▼
  │ ObjectSchema │                  ┌───────────────┐
  └──────┬───────┘                  │   MCPServer   │
         │ 校验                     └───────┬───────┘
         ▼                                  │
  ┌──────────────┐   filter/order   ┌───────▼───────┐
  │ RecordStore  │◄─────────────────│  QueryEngine  │
  │ CRUD + 关联   │                  └───────────────┘
  └──────┬───────┘
         │ 每次变更
         ▼
  ┌──────────────┐
  │ ActivityLog  │  可追溯、可统计
  └──────────────┘
```

关键设计：

- **schema 是唯一真相源**：必填、默认值、类型、唯一、关联目标全部写在 `FieldDef` 上，写入时集中校验，避免散落的 if。
- **关联存 id、查询时展开**：`opportunity.company` 保存 `company-1`，`resolve_relation()` 按需解析，查询 DSL 用 `company.name` 下钻。
- **查询与存储解耦**：`QueryEngine` 只读 `RecordStore.list()`，过滤、排序、投影、分页都是纯函数式管线，容易加操作符。
- **MCP 是能力边界**：AI 只能看到注册过的工具与参数 schema，参数先校验再执行，所有调用自动写活动日志。

## 三、目录结构

```
twenty-crm/
├── src/
│   ├── __init__.py
│   ├── schema.py      # 对象模型：FieldDef / ObjectSchema / 内置三个对象
│   ├── store.py       # 数据层：CRUD / 唯一性 / 关联查询
│   ├── query.py       # 查询引擎：select / filter / order / limit
│   ├── activity.py    # 活动日志：timeline / 按记录过滤 / 统计
│   ├── mcp.py         # MCP Server：工具发现 / 参数校验 / 调用
│   └── cli.py         # 命令行演示入口
├── tests/
│   ├── test_core.py        # 22 项单元测试
│   └── make_screenshots.py # 截图生成脚本
├── screenshots/
│   ├── 01-cli-demo.png
│   └── 02-unit-tests.png
└── README.md
```

## 四、运行过程（本人实测，Windows + Python 3.13）

### 环境要求

仅 Python 3.8+，无需 pip 安装任何包。生成截图时才需要 Pillow（可选）。

### 步骤 1：运行核心能力演示

```bash
cd twenty-crm
python -m src.cli demo
```

真实输出（节选）：

```
[1] 定义自定义对象（company / person / opportunity）
  company      字段 3 个: name:text*, industry:text, employees:int
  person       字段 4 个: name:text*, email:text*, company:relation, title:text
  opportunity  字段 6 个: name:text*, amount:float*, stage:text, company:relation, owner:relation, close_date:date

[3] 查询商机：过滤 + 排序 + 关联下钻
    远航数据-私有化部署           ￥   280000  proposal     客户=远航数据 负责人=陈铮
    星云科技-年度订阅            ￥   120000  negotiation  客户=星云科技 负责人=林晓

[4] AI Agent 通过 MCP 发现并调用工具
  发现 7 个工具:
    create_record      必填参数: object_name,data
    query_records      必填参数: object_name
  已拦截: 工具 create_record 参数 data 类型应为 dict，实际 str
```

完整输出见截图 `screenshots/01-cli-demo.png`：

![CLI 演示](screenshots/01-cli-demo.png)

### 步骤 2：运行单元测试

```bash
python -m unittest discover -s tests -v
```

真实输出：

```
Ran 22 tests in 0.004s

OK
```

22 项测试覆盖 schema 必填/类型/未知字段、CRUD、唯一性冲突、关联校验与展开、filter 操作符、排序分页、关联下钻、MCP 工具发现/调用/参数校验/审计日志，全部通过。

![单元测试](screenshots/02-unit-tests.png)

### 步骤 3：直接用查询引擎查一条数据

```bash
python -c 'from src.schema import builtin_schemas; from src.store import RecordStore; from src.query import QueryEngine; s=builtin_schemas(); st=RecordStore(s); c=st.create("company",{"name":"Acme"}); st.create("opportunity",{"name":"试用转正","amount":88000,"company":c["id"]}); print(QueryEngine(st).execute("opportunity",{"select":["name","amount","company.name"],"filter":{"amount":{"$gte":50000}}}))'
```

真实输出：

```
[{'name': '试用转正', 'amount': 88000, 'company.name': 'Acme'}]
```

### 步骤 4：重新生成截图（可选）

```bash
pip install pillow
python tests/make_screenshots.py
```

本机实测使用专用 Python（已内置 Pillow）：

```bash
"C:/Users/mayuzhou/.workbuddy/binaries/python/envs/default/Scripts/python.exe" tests/make_screenshots.py
```

## 五、与原版 Twenty CRM 的差距

这是教学向精简实现，刻意省略了：真实数据库与迁移、GraphQL 服务端与权限中间件、前端工作台、完整的对象关系图与缓存、OAuth/SAML 认证、多租户隔离。保留的是最核心的设计思想——**声明式数据模型 + 灵活查询 + 能力可被 AI 调用 + 操作可审计**。核心代码约 600 行，适合作为理解 AI 原生 CRM 的入口。

## 六、许可

MIT — 可自由使用、修改、商用。
