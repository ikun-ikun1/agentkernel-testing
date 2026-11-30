# 测试策略（Test Strategy）

> 本文是这个项目的**测试主线文档**：回答「测什么、为什么先测这个、怎么测、测到什么程度算够、什么还测不了」。
> 项目定位：以「验证」为主线的 Agent Runtime 研究原型——代码是产物，测试与证据是主旨。

---

## 1. 被测系统模型

```
CLI ──> Agent(ReAct 循环) ──> LLM 端口（可替换为 fake / 真实 API）
                │
                ├─> Tool Registry（契约校验 / allowlist / 256KB 上限 / 内置工具）
                ├─> Context Policy（首条保留 / compact / truncate）
                ├─> Memory 端口（SQLite 测试适配器 / MySQL 8 事实源）
                ├─> RAG（解析 / 增量入库 / ngram 检索 / 引用）
                └─> MCP（Content-Length 帧 / JSON-RPC / profile 白名单）
```

| 层 | 可测性设计 | 测试手段 |
|---|---|---|
| LLM | 端口注入（`ports/llm.py`） | 换成假客户端，模型行为变成可控自变量 |
| Memory | 端口 + 双适配器 | SQLite 跑单测，MySQL 8 跑集成 |
| Tool | 注册表 + 契约 | 直接对契约与 allowlist 做断言 |
| RAG | 存储端口 | 真实 SHA-256 + 假向量后端 |

**建模结论**：唯一不可控的是外部 LLM 与外部 MySQL，两者都被端口隔离 —— 这是能写确定性用例的前提。

---

## 2. 风险矩阵（先测什么）

排序依据：**发生概率 × 业务影响 × 可探测性**（越难发现越优先）。

| # | 风险 | 概率 | 影响 | 可探测性 | 覆盖用例 |
|---|---|---|---|---|---|
| R1 | 模型输出非法 JSON / 未知工具 → 崩溃或越权执行 | 高 | 高（全链路不可用 / 越权） | 中 | `test_json_repair*`、`test_fuzz_corpus`、`test_agent` |
| R2 | 多进程写同一会话 → 丢更新 / 时间回退 | 中 | 高（数据损坏） | **低** | `test_mysql_multiprocess`、`test_mysql_integration` |
| R3 | 迁移失败 / 半迁移旧库 | 中 | 高（起不来） | 低 | `test_migrations`、`test_schema_validation` |
| R4 | 工具结果注入（提示注入 / 标记逃逸 / 超长） | 中 | 高（行为被劫持） | **低** | `test_injection_isolation`、`test_security` |
| R5 | 上下文膨胀 → 早期约束丢失 | 高 | 中（答非所问） | 低 | `test_agent`、`test_budget`、`context` 用例 |
| R6 | RAG 新鲜度（改文档不更新 / 重复入库） | 高 | 中（答错） | 中 | `test_rag`、`test_data_representativeness` |
| R7 | 审计/观测缺失或泄密 | 中 | 中（无法复盘 / 合规） | 中 | `test_observability`、`test_otel`、`test_data_representativeness` |
| R8 | 交付不可重复（本地绿 CI 红） | 中 | 中（信任崩塌） | 中 | CI 0-skip、锁文件校验、环境矩阵 |

---

## 3. 测试分层

| 层 | 范围 | 手段 | 代表文件 |
|---|---|---|---|
| 单元 | 解析、契约、上下文策略、预算 | pytest + 假 LLM | `test_json_repair.py`、`test_registry.py`、`test_budget.py` |
| 组件 | 工具执行、审批、审计、观测 | 直接构造 + 注入 | `test_approval_write_tool.py`、`test_observability.py` |
| 协议 | MCP 帧、JSON-RPC | 字节级构造 | `test_framing_edges.py`、`test_server_rpc.py`、`test_mcp.py` |
| 集成 | 真实 MySQL 8、迁移往返 | DSN 驱动 | `test_mysql_integration.py`、`test_migrations.py` |
| 并发 | 多进程 / 多线程写同一会话 | 20×20、4×8 交错 | `test_mysql_multiprocess.py`、`test_data_representativeness.py` |
| 模糊 | 坏 JSON、非法帧 | 固定种子语料（500 + 100） | `test_fuzz_corpus.py` |
| 安全 | 注入隔离、env 白名单、路径逃逸、密钥脱敏 | 断言 + 扫描 | `test_injection_isolation.py`、`test_env_security.py` |
| 评测 | golden set（mock 50 / live 24） | `eval.py` / `scripts/eval_live.py` | `evals/` |
| 运维 | 体检、备份恢复、日志保留 | 脚本级 | `test_doctor.py`、`test_backup_restore.py`、`test_retention.py` |
| 架构 | 分层边界（ports/adapters） | 结构断言 | `test_architecture.py`、`test_shims_removed.py` |

---

## 4. 用例设计方法落地

| 方法 | 落地方式 | 例子 |
|---|---|---|
| 等价类 | 工具参数分「合法 / 缺失 / 类型错 / 越界」 | `test_registry` 参数校验 |
| 边界值 | 256KB payload、`MAX_STEPS`、TEXT 65535 字节、title 255 | `test_data_representativeness` |
| 状态迁移 | 审批 pending→executing→executed/error，含非法迁移 | `test_approval_write_tool` |
| 错误猜测 | 代码围栏、单引号、尾逗号、重复 key、emoji、零宽字符 | `test_json_repair_edges`、`test_data_representativeness` |
| 故障注入 | 假模型返回坏 JSON / 未知工具 / 超长 | `test_agent`、`test_fuzz_corpus` |
| 组合 | 多工具调用、帧边界组合 | `test_mcp`、`test_framing_edges` |
| 随机 + 可复现 | 固定种子 fuzz，失败可重放 | `test_fuzz_corpus` |

---

## 5. 数据代表性矩阵

**动机**：只喂 `"hello"` / `"msg-1"` 这种 ASCII 短串，只能证明「SQL 通」，证明不了数据模型成立。

| 维度 | 已覆盖 | 用例 |
|---|---|---|
| 字符集 | utf8mb4 4 字节 emoji、组合 emoji、国旗、中日韩混排 | `test_four_byte_emoji_and_mixed_cjk_roundtrip` |
| 字节边界 | `TEXT` 65535 字节可写 / 65536 报错 | `test_text_column_byte_boundary_65535` |
| 长度边界 | title 255 / 256、role 32 / 33 | `test_title_255_and_role_32_boundaries` |
| 空值与不可见字符 | 空串、零宽空格、全角空格、制表符不被 trim | `test_empty_and_invisible_content_preserved` |
| 时间语义 | `DATETIME(6)` 时序、`updated_at == MAX(created_at)` | `test_timestamp_ordering_is_chronological` |
| 写入语义 | 适配器写入的时间必须是 UTC naive，且与当前时间一致（不依赖数据库对裸 SQL 的隐式解释） | `test_adapter_writes_utc_naive_timestamps` |
| 有数据迁移 | 先灌 100 行再 downgrade→upgrade，数据不丢 | `test_migration_roundtrip_preserves_existing_rows` |
| 并发形态 | 4 会话 × 8 线程交错写，不串会话 | `test_multi_session_concurrent_writes_no_crosstalk` |
| 增量入库 | 真实 SHA-256：同内容不重复 chunk、变更整体替换 | `test_knowledge_incremental_replace_by_real_checksum` |
| 检索正确性 | 中文 ngram 命中正确文档、引用 doc_name 正确 | `test_chinese_ngram_query_cites_correct_document` |
| 审计大载荷 | 180KB 载荷 + 内嵌 Key：脱敏 + 截断 | `test_audit_log_redacts_and_truncates_large_payload` |

**仍未覆盖**：10 万行级数据量、慢查询与索引退化、连接池耗尽、跨版本 MySQL 差异、真实业务语料评测。

---

## 6. 非功能测试

| 类型 | 做法 | 现状 |
|---|---|---|
| 并发 | 行锁串行化 + 退避重试；20×20 多进程 | 已覆盖 |
| 超时/降级 | LLM 超时、MCP 不可用、向量后端缺失 → 降级不崩 | 已覆盖 |
| 安全 | 注入隔离、env 白名单、路径逃逸、密钥脱敏 | 已覆盖 |
| 可观测 | JSONL 字段、trace/span、成本 | 已覆盖 |
| 可恢复 | 备份/恢复演练、迁移升降级往返 | 已覆盖 |
| 性能 | `scripts/bench.py` 本机基线 | 仅基线，无容量规划 |
| 长稳/混沌 | — | **未覆盖** |

---

## 7. 环境矩阵与执行口径

| 环境 | 命令 | 期望结果 |
|---|---|---|
| 无 MySQL、无 Key | `pytest -q` | 226 passed / 18 skipped |
| MySQL 8 + 无 Key | `AGENTKERNEL_MYSQL_TEST_DSN=... pytest -q` | **243 passed / 1 skipped** |
| MySQL 8 + 真实 Key | `make eval-live` | 24 条任务集。**Key 由测试使用者自带，项目不代持、不托管** |

覆盖率口径：
- 无 MySQL：**77%**（缺 5 条集成用例覆盖的存储层）
- 有 MySQL：**84.84%**，`make coverage` 带 `--cov-fail-under=80` 门槛

---

## 8. 退出标准（什么算「测够了」）

| # | 标准 | 当前 |
|---|---|---|
| 1 | 全量用例 0 失败 | ✅ 243 passed |
| 2 | 0 skip（live 除外） | ✅ 1 skipped（live，需 Key） |
| 3 | 覆盖率 ≥80%（有 MySQL） | ✅ 84.84% |
| 4 | lint / format / mypy 全绿 | ✅ `make check: OK` |
| 5 | 迁移升降级往返通过 | ✅ `test_migrations` |
| 6 | 关键不变量有断言（不丢消息、时间不回退） | ✅ 多进程用例 |
| 7 | 安全扫描执行 | ⚠️ gitleaks/semgrep 依赖本机安装，未纳入常规执行 |
| 8 | 真实模型链路验证 | ⏸ 由使用者自带 Key 自行执行；项目不代持 Key，故不计入项目门禁 |

> 前 6 条达到即「可交付研究原型」。第 7 条需本机装扫描工具；第 8 条由使用者自带 Key 执行（项目不代持）。
> 无论第 8 条是否执行，都**不构成「可上线」或「零缺陷」结论**——测试只给证据，不给结论。

---

## 9. 跨环境测试原则

1. **只断言我们自己的契约，不断言底层组件的隐式行为。**
   例：不要断言「裸 SQL 写入带时区偏移的字符串，MySQL 会存成什么」——这取决于
   数据库版本与驱动，8.0.29 丢弃偏移、8.0.4x 可能换算成 UTC。这类断言在本地绿、CI 红
   （或反过来），属于**测错了对象**。正确做法是断言适配器写入的值（UTC naive、等于当前时间）。
2. **依赖外部服务版本的用例，要么固定版本，要么把版本差异写成显式分支。**
3. **同一条断言不能既想测业务又想说环境。** 测试失败时先问：是代码错了，还是我断言了别人的实现细节。

## 10. 不测什么（诚实边界）

- 不做性能压测与容量规划（只有本机基线）
- 不做长稳 / 混沌 / 故障演练
- 不做多租户、鉴权、前端 UI 测试（项目边界即无这些能力）
- 不宣称「零缺陷」：测试只能证明已覆盖路径符合预期，不能证明不存在缺陷

---

## 11. 复现

```bash
# 1) 离线（无 MySQL / 无 Key）
make check

# 2) 集成（需 MySQL 8）
export AGENTKERNEL_MYSQL_TEST_DSN='mysql+pymysql://user:pass@127.0.0.1:3306/agentkernel_test'
.venv/bin/python -m pytest -q

# 3) 覆盖率
make coverage

# 4) 运维脚本（无数据时按失败处理：trace 退出 2、report 退出 3）
#    make trace / make report / make prune

# 5) 只看数据代表性用例
.venv/bin/python -m pytest tests/test_data_representativeness.py -v
```
