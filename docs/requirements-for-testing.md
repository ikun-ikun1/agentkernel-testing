# AgentKernel 测试用需求规格说明书（SRS-T）

> 版本：v1.0 ｜ 日期：2026-12-04 ｜ 适用：AgentKernel v0.5.x
> 用途：作为测试设计基线，每条需求可追踪到验收标准与测试文件。
> 依据：`README.md`、`docs/status.md`、`docs/production-problems.md`、`docs/test-strategy.md`

---

## 1. 文档说明

- **目的**：把「系统应该做什么」写成可判定的条目，供用例设计、覆盖评估与缺陷判定使用。
- **读者**：测试执行者、复核人。
- **约定**：需求编号 `FR-xx`（功能）/ `NFR-xx`（非功能）；每条必须带可判定的「验收标准」。

## 2. 系统概述

| 项 | 内容 |
|---|---|
| 定位 | 不依赖 Agent 框架的 Python CLI 研究原型，自行实现 ReAct 运行时、工具调用、MCP 协议与本地检索 |
| 运行形态 | 命令行交互，无 Web / 无 UI |
| 数据 | MySQL 8 为事实源；SQLite 为测试适配器 |
| 外部依赖 | LLM（OpenAI 兼容，可替换为假实现）、MySQL 8、可选向量后端 |
| 边界 | 不提供多租户、鉴权、在线服务；不承诺生产 SLA 与检索准确率 |

## 3. 术语

| 术语 | 含义 |
|---|---|
| ReAct | 思考 → 行动 → 观察 → 回答的循环 |
| 观察（observation） | 工具执行结果回灌给模型 |
| 契约 | 模型输出的 JSON 结构约定（`action` / `actions` / `final_answer`） |
| allowlist | 允许执行的工具名清单 |

## 4. 功能需求

### FR-01 ReAct 主循环

- **描述**：接收用户输入，循环「调用模型 → 解析 → 执行工具 → 回灌观察」，直到 `final_answer` 或达到步数上限。
- **规则**：单轮最多 `MAX_STEPS`（默认 10）步；单轮工具调用上限默认 5（`AGENTKERNEL_MAX_TOOL_CALLS_PER_TURN`）；超限终止并给出可读错误。
- **输出**：最终回答文本；每轮产生 1 条 `turn` 事件。
- **异常**：模型输出无法解析 → 按普通文本回答（见 FR-03）。
- **验收标准**：
  1. 多轮对话中第 N 轮仍能引用第 1 轮的要求；
  2. 达到 `MAX_STEPS` 时不进入死循环；
  3. 每轮 `turn` 事件的 `success` 字段正确。

### FR-02 工具注册与契约校验

- **描述**：注册表维护工具名称、描述与参数 schema；模型调用必须命中 allowlist 且参数合法才执行。
- **规则**：未注册工具不执行；必填缺失 / 类型错误返回可读错误；payload 上限 256KB。
- **验收标准**：
  1. 调用未知工具时无任何副作用；
  2. 缺参或类型错误返回明确错误；
  3. 超过 256KB 被拒绝。

### FR-03 坏 JSON 分层修复

- **描述**：模型可能输出带代码围栏、前后噪声、单引号、尾逗号的 JSON。
- **规则**：提取 → 修复 → 降级三层；修复失败按纯文本回答，不抛未捕获异常。
- **验收标准**：
  1. 代码围栏 / 尾逗号 / 单引号可修复并执行；
  2. 完全无法解析时不崩溃、降级为文本；
  3. 任意字符串输入只返回 dict 或 None。

### FR-04 上下文管理

- **描述**：长会话下保留首条用户要求，超限时压缩旧消息，压缩失败再截断。
- **规则**：首条用户消息不可丢；压缩失败必须 fallback 截断；会话 token 预算默认 150000。
- **验收标准**：
  1. 极长对话后首条要求仍可取回；
  2. 压缩失败时上下文仍被裁剪且不抛异常；
  3. 超出预算时产生 `budget` 事件。

### FR-05 会话与消息持久化

- **描述**：会话、消息、工具日志持久化；同一会话的写操作需串行化。
- **规则**：写事务内先对会话行加锁（`SELECT ... FOR UPDATE`）再写消息并更新 `updated_at`；遇到 1213 死锁 / 1205 锁等待超时重试，最多 3 次，指数退避加抖动。
- **验收标准**：
  1. 多进程并发写不丢消息、不重复；
  2. `updated_at` 不早于最后一条消息；
  3. 会话不存在时给出明确错误，不静默创建。

### FR-06 工具审计

- **描述**：每次工具调用落一条审计，含工具名、动作、参数摘要、结果摘要、成功与否、耗时。
- **规则**：写库前脱敏并截断；不记录完整敏感内容。
- **验收标准**：
  1. 每次调用有且仅有一条记录；
  2. 密钥类内容被脱敏；
  3. 超长载荷被截断并带标记。

### FR-07 知识库入库与检索

- **描述**：PDF / MD / TXT 入库，增量更新，检索结果带来源。
- **规则**：SHA-256 计算文档指纹；指纹未变不重建；chunk id 稳定；默认 MySQL ngram 词法检索；向量后端可用时叠加，不可用则回退；结果携带 `doc_name` / `page` / `section`。
- **验收标准**：
  1. 同内容重复入库不产生重复 chunk；
  2. 文档变更后 chunk 随之更新；
  3. 检索结果含来源元数据；
  4. 向量后端不可用时自动回退且不报错。

### FR-08 MCP 客户端与服务端

- **描述**：自实现 Content-Length 帧与 JSON-RPC：`initialize` → `tools/list` → `tools/call`。
- **规则**：请求 ID 必须回应；未知方法返回 JSON-RPC 错误；非法帧抛 `MCPFramingError`；外部 server 仅接受 profile 声明的命令与白名单环境变量。
- **验收标准**：
  1. 三类请求均得到正确响应；
  2. 非法帧不崩溃，只抛指定异常；
  3. 未在 profile 中声明的命令被拒绝。

### FR-09 CLI

- **描述**：提供参数与交互命令。
- **命令**：`/help`、`/new`、`/sessions`、`/history`、`/ingest <路径>`、`/docs`、`/logs`、`/quit`（别名 `q`、`exit`）。
- **参数**：`--db`、`--docs`、`--kb-db`、`--kb-backend`、`--mcp-profile`、`--mcp-profiles-file`、`--mcp`、`--migrate`。
- **验收标准**：
  1. 每个命令有输出且不崩溃；
  2. 非法参数给出用法提示；
  3. 未配置 DSN 时明确报错，不猜测默认口令。

### FR-10 数据库迁移

- **描述**：schema 变更走 Alembic，可升降级。
- **规则**：迁移 0001 → 0002 → 0003；时间列为 `DATETIME(6)` 且写入 UTC naive；迁移前校验历史时间数据为 UTC，否则拒绝迁移并给出处理指引。
- **验收标准**：
  1. `upgrade → downgrade → upgrade` 往返成功；
  2. 有数据时迁移数据不丢；
  3. 历史数据非 UTC 时迁移失败并给出明确指引。

### FR-11 可观测

- **描述**：每轮写 JSONL 事件；可生成周报与 span 树。
- **规则**：`turn` / `tool` / `budget` 事件；含 `trace_id`、`turn_id`、span、token、成本。
- **验收标准**：
  1. 每轮至少 1 条 `turn` 事件；
  2. 工具事件含耗时与成功标记；
  3. 成本字段可累计。

### FR-12 安全边界

- **描述**：限制工具与外部依赖的能力边界。
- **规则**：无 shell / eval；计算器使用 AST 白名单；文档根 `realpath` 校验并拒绝 symlink 逃逸；子进程环境变量清洗；DSN 与密钥脱敏；工具结果按不可信数据包裹；LLM 出站域名 allowlist。
- **验收标准**：
  1. 路径逃逸被拒绝；
  2. 密钥不出现在日志与审计中；
  3. 工具结果中的指令不改变系统规则。

### FR-13 评测

- **描述**：内置 golden set，支持离线 mock 与真实模型两种跑法。
- **规则**：mock 50 条（`evals/golden_mock.jsonl`）、live 20 条（`evals/golden_live.jsonl`）；失败需给出原因；结果可复现。
- **验收标准**：
  1. mock 50/50 通过；
  2. 无 Key 时 live 明确失败，不静默通过；
  3. 报告含成功率、p95、成本。

### FR-14 运维脚本

- **描述**：提供体检、周报、追踪、清理、备份与恢复演练。
- **规则**：`doctor` 7 项检查；无数据时脚本必须失败退出，不静默成功。
- **验收标准**：
  1. `doctor` 全 PASS 且缺项明确；
  2. 无日志时 `report` 退出码非 0；
  3. 备份 / 恢复演练校验行数一致。

## 5. 非功能需求

| 编号 | 类别 | 要求 |
|---|---|---|
| NFR-01 | 性能 | CLI 启动 p95 ≤ 200ms；单轮工具调用 p95 ≤ 50ms；MCP 查询 p95 ≤ 100ms（基线见 `make bench`） |
| NFR-02 | 并发 | 20 进程 × 20 次写同一会话：0 丢失、0 重复、时间戳不回退 |
| NFR-03 | 健壮性 | 任意畸形输入 0 崩溃 0 挂起（500 条坏 JSON + 100 条非法帧） |
| NFR-04 | 可维护 | ruff 与 mypy 0 错误；分层边界有断言（ports / adapters） |
| NFR-05 | 可移植 | Python 3.11；MySQL 8；镜像非 root、体积 < 400MB |
| NFR-06 | 覆盖率 | 总体 ≥ 80%（含 MySQL 环境）；核心模块 ≥ 90%（目标） |
| NFR-07 | 安全 | 高危操作默认拒绝；密钥不落库、不落日志 |
| NFR-08 | 可重复 | 锁文件固定依赖；迁移可往返；固定种子可复现 |

## 6. 接口与数据规格

### 6.1 CLI 参数

`--db`、`--docs`、`--kb-db`、`--kb-backend`、`--mcp-profile`、`--mcp-profiles-file`、`--mcp`、`--migrate`

### 6.2 交互命令

`/help`、`/new`、`/sessions`、`/history`、`/ingest`、`/docs`、`/logs`、`/quit`

### 6.3 MCP 帧

Content-Length 头 + JSON-RPC 2.0；方法 `initialize` / `tools/list` / `tools/call`。

### 6.4 数据表

`sessions`、`messages`、`tool_logs`、`documents`、`chunks`

### 6.5 字段约束

| 字段 | 约束 |
|---|---|
| `messages.content` | `TEXT`，≤ 65535 字节 |
| `sessions.title` | ≤ 255 字符 |
| `messages.role` | ≤ 32 字符 |
| 时间列 | `DATETIME(6)`，写入 UTC naive |
| 字符集 | utf8mb4 |

### 6.6 环境变量

`AGENTKERNEL_DB_URL`、`AGENTKERNEL_DB_PATH`、`AGENTKERNEL_KB_DSN`、`AGENTKERNEL_DOC_ROOTS`、
`AGENTKERNEL_MCP_PROFILES`、`AGENTKERNEL_ALLOWED_LLM_HOSTS`、`AGENTKERNEL_LOG`、
`AGENTKERNEL_LLM_TIMEOUT`、`AGENTKERNEL_LLM_MAX_RETRIES`、`AGENTKERNEL_MAX_SESSION_TOKENS`、
`AGENTKERNEL_MAX_TOOL_CALLS_PER_TURN`、`AGENTKERNEL_LIVE_API`、`AGENTKERNEL_ALLOW_RAW_MCP`；
`DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL`。

## 7. 需求 → 测试映射

| 需求 | 测试文件 |
|---|---|
| FR-01 / FR-03 | `tests/test_agent.py`、`tests/test_json_repair.py`、`tests/test_json_repair_edges.py` |
| FR-02 | `tests/test_registry.py`、`tests/test_agent.py` |
| FR-04 | `tests/test_agent.py`、`tests/test_budget.py` |
| FR-05 | `tests/test_mysql_integration.py`、`tests/test_mysql_multiprocess.py` |
| FR-06 | `tests/test_observability.py` |
| FR-07 | `tests/test_rag.py`、`tests/test_data_representativeness.py` |
| FR-08 | `tests/test_mcp.py`、`tests/test_framing_edges.py`、`tests/test_server_rpc.py` |
| FR-09 | `tests/test_cli.py` |
| FR-10 | `tests/test_migrations.py`、`tests/test_data_representativeness.py` |
| FR-11 | `tests/test_observability.py`、`tests/test_otel.py` |
| FR-12 | `tests/test_injection_isolation.py`、`tests/test_env_security.py`、`tests/test_security.py` |
| FR-13 | `tests/test_eval_live_runner.py`、`evals/` |
| FR-14 | `tests/test_doctor.py`、`tests/test_backup_restore.py`、`tests/test_ops_scripts.py`、`tests/test_retention.py` |
| 数据形态 | `tests/test_data_representativeness.py` |
| 架构边界 | `tests/test_architecture.py`、`tests/test_shims_removed.py` |

## 8. 验收准则（退出标准）

| 编号 | 准则 | 当前基线 |
|---|---|---|
| E1 | 全量用例 0 失败 | 离线 226 passed；有 MySQL 243 passed |
| E2 | 除 live 外 0 skip | 有 MySQL：243 passed / 1 skipped（该 1 条为 live）；离线：226 passed / 18 skipped（MySQL 与 live 依赖） |
| E3 | 覆盖率 ≥ 80%（有 MySQL） | 84.8% |
| E4 | ruff / format / mypy 全绿 | `make check` 通过 |
| E5 | 迁移升降级往返通过（含 100 行数据） | 通过 |
| E6 | 并发不变量成立 | 通过 |
| E7 | 畸形输入 0 崩溃 0 挂起 | 通过 |

## 9. 不承诺范围

- 无 UI / Web / 多租户 / 鉴权，不提供在线服务；
- 不承诺检索准确率与生成质量（无标注评测集）；
- 不做容量规划、长稳与混沌测试；
- 无 API Key 时，正常对话链路与审批执行链路不纳入验收。
