# Changelog

本项目遵循 [Semantic Versioning](https://semver.org/)；格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。

## [0.6.0] - 2026-12-01

### Changed

- **时间列改为 `DATETIME(6)`（UTC naive）**：`sessions.created_at/updated_at`、`messages.created_at`、
  `tool_logs.created_at` 原为 `String(64)` 的 ISO 字符串，跨时区偏移会按字典序比较取错最大值
  （`MAX(created_at)` 可能选到「字面更大但实际更早」的行）。迁移 `0003_datetime_columns` 完成类型切换，
  历史数据要求为 UTC(`+00:00`)，否则迁移直接失败并给出手工处理指引，不做静默换算。
- 会话标题超长不再静默截断：`create_session` 显式校验 255 字符上限并抛 `MySQLStoreError`；
  建会话语句从 `INSERT IGNORE` 改为 `ON DUPLICATE KEY UPDATE id = id`（保持幂等，但不吞真实错误）。
- `list_sessions` 在适配器边界把 `DATETIME` 转回 ISO 字符串，保持 `RuntimeStore` 端口契约不变。
- **运维脚本不再静默成功**：`scripts/trace.py` 在日志不存在/为空、或日志里没有任何 trace 事件时
  打印原因到 stderr 并退出 2；`scripts/report.py` 在 0 个 turn 事件时**拒绝生成报告**并退出 3
  （确需空报告加 `--allow-empty`）。
- 评测口径写明：真实模型 Key 由**使用者自带**，项目不代持、不托管；无 Key 时 live 用例按 skip 处理并给出原因。

### Tests

- 新增 `tests/test_data_representativeness.py`（12 条）：utf8mb4 emoji/中日韩混排、`TEXT` 65535 字节边界、
  title/role 长度边界、空串与零宽字符、时间列时序、有数据时迁移往返、多会话并发不串、
  真实 SHA-256 增量入库、中文 ngram 检索引用、审计大载荷脱敏与截断。
- 新增 4 条运维脚本退出码用例（trace 退出 2、report 退出 3、`--allow-empty` 生效）。
- 用例总数 **244**（无 DSN 226 passed / 18 skipped；有 DSN 243 passed / 1 skipped）。
- 修掉一条脆弱断言：`test_migration_heads_from_repo` 不再写死具体 revision，改为断言「仓库只有一个 head」。

## [0.5.0] - 2026-10-31

### Added

- P0-1：本地受控写工具 `write_workspace_file`（应用层工作区路径约束：只写工作区、64KB 上限、拒绝路径/symlink 逃逸；非 OS 级沙箱）。
- 注入式 `approval_fn` + CLI y/N 审批（默认拒绝；非交互/EOF/超时拒绝）；审批与幂等审计字段写入 tool 事件。
- 单进程幂等：同 session + tool + 规范化参数（或显式 key）重复请求返回首次结果并标记 `deduplicated`。
- P0-2：24 条真实模型任务集 + `scripts/eval_live.py`（JSON/Markdown 报告、成本上限、超时/重试）；首轮 23/24，澄清 1 条歧义任务后 24/24；p95 1.77s，成本 $0.006988。

### Security

- 审计参数只记录摘要：content/text 只记长度，其余字段 redact + 截断；不记录完整敏感内容。

### Tests

- 227 tests；新增 20 条审批/写工具/幂等/审计用例 + 4 条 runner 纯函数测试。

## [0.4.0] - 2026-10-30

### Breaking

- 删除全部兼容 shim：`memory/{base,mysql_store,sqlite_store}.py`、`runtime/llm.py`、`rag/{ingest,mysql_store}.py`、`mcp/{framing,client,server}.py`。旧 import 现在直接 `ModuleNotFoundError`，迁移表见 `docs/migration-shims.md`。
- 删除旧入口 `python -m agentkernel.mcp.server`；使用 `python -m agentkernel.mcp_server`。

### Changed

- 全仓内部引用已清零旧路径；兼容测试改为断言旧路径必须 ImportError、canonical 路径可用。

## [0.3.1] - 2026-10-30

### Deprecated

- 旧 import 路径（memory/base、memory/*_store、runtime/llm、rag/ingest、rag/mysql_store、mcp/framing|client|server）保留但 import 时发 `DeprecationWarning`，计划 v0.4.0 删除；迁移表见 `docs/migration-shims.md`。

### Changed

- 内部代码（src/eval）全部改走 canonical 路径；新增 `python -m agentkernel.mcp_server` 入口。
- 新增 11 条兼容测试：旧路径仍可 import 且告警，canonical 路径不告警。

### Tests

- 203 个测试；CI `202 passed / 1 deselected(live) / 0 skipped`；覆盖率 84%+。

## [0.3.0] - 2026-10-30

### Changed

- 架构 A1–A6：CLI 组合根、Memory/LLM/MCP 端口与适配器、RAG 拆分、事件组装外移；旧 import shim 保留一个版本，CLI/schema/安全/D4 行为不变。
- A7.1：`Agent` 接收注入的 `LLMClient`，composition/eval 创建 adapter；`runtime/agent.py` 不再 import `runtime.llm` shim。
- A7.2：ReAct 循环、上下文策略、工具执行/观察格式化外移到 `application/` + `domain/`；`Agent` 变为 184 行 facade。
- A7.3：明确不新增空 EventSink/KnowledgeStore 接口；架构断言覆盖 ports/adapters/observability。

### Tests

- 192 个测试；CI `191 passed / 1 deselected(live) / 0 skipped`；覆盖率 84.4%（门槛 80%）。

## [0.2.0] - 2026-10-30

### Added

- 可选 OTLP/HTTP JSON 导出：`OTEL_EXPORTER_OTLP_ENDPOINT` 开关、后台有界队列、本地假 collector 测试；无外部 SDK 依赖。
- fuzz 语料：固定种子生成 500 条坏 JSON + 100 条非法 MCP 帧，纳入 `make check` 与 `make fuzz`。

### Fixed

- 深层嵌套 JSON 触发 `RecursionError` 时不再向上抛，按不可修复降级为纯文本。

### Tests

- 181 个测试；CI `180 passed / 1 deselected(live) / 0 skipped`；覆盖率 83.34%（门槛 80%）。
- `uv build` 产出 wheel/sdist；在干净 venv 安装 wheel，`agentkernel.__version__ == 0.2.0`，CLI smoke EXIT=0。

## [0.1.0] - 2026-10-30

首个可回滚版本：ReAct Runtime、MCP、MySQL 主存储与观测/安全/运维门禁的第一轮收口。

### Added

- ReAct 主循环、单/多工具调用、观察回灌、上下文 truncate/compact，以及分层 JSON 修复与纯文本降级。
- 手写 JSON Schema 子集校验、工具名 allowlist、payload 上限；AST 计算器，无 shell/eval。
- MySQL 8 主存储（会话/消息/工具审计）、SQLite 测试适配器；SHA-256 增量入库、MySQL ngram、可选 Chroma + RRF。
- MCP client/server；外部 server 只接受命名 profile + 精确 argv + env 白名单。
- 结构化 JSONL 观测（turn/tool/span）、trace_id、token/成本（版本化定价表）、写库前脱敏；`make report/trace/prune`。
- 安全基线：文档根 realpath 白名单、LLM 出站 allowlist、工具结果不可信隔离、gitleaks/semgrep/pip-audit。
- 数据保护：`make backup`（保留 7 份、sha256）、`make restore-drill`（临时库恢复 + 行数校验 + 报告）。
- 会话预算：单会话 150k tokens、单轮 5 次工具调用，超限写 `budget_exceeded` 并降级返回。
- 运维：`docs/runbook.md`（6 场景）、`make doctor`（7 项体检）、事故模板与首次复盘记录。
- CI 4 个 job：test（MySQL service + 0-skip）、eval-minimal、security、docker（<400MB 门禁）。

### Changed

- schema 只由 Alembic 管理（0001/0002），删除启动时 `create_all` 与 ALTER 兜底；缺失时给出 `--migrate` 指引。
- MySQL 端口绑定回环地址；默认口令/默认 DSN 全部移除，缺失即报错。
- 基础镜像改为精确 tag `python:3.11.15-slim` / `mysql:8.0.46`（digest 固定见 G-45/G-46，未完成）。

### Fixed

- 迁移 0001 downgrade 的外键顺序（先删子表，避免 MySQL 1553）；alembic 日志配置不再禁用既有 logger。
- 备份不再把 `CREATE DATABASE/USE` 写回源库；恢复演练先校验目标库名与行数。
- 测试统一使用 `sys.executable`，不再依赖 PATH 中的 `python3.11`。
- MCP 帧解析、JSON 修复边界、CLI 退出码与 schema 校验的缺口用例补齐。

### Security

- 移除内置默认口令（G-06）；DSN/密钥在异常与日志中脱敏。
- 文档读取限制在 `AGENTKERNEL_DOC_ROOTS`，拒绝 `../`、symlink 逃逸、超大小/数量。
- 工具结果以 `<untrusted_tool_result>` 包裹并截断，防止提示注入逃逸。

### Tests

- 174 个测试；CI `173 passed / 1 deselected(live) / 0 skipped`；覆盖率 82.89%（门槛 80%）。
- `make eval`：mock golden set 50/50；live set 20 条数据就绪。

[0.5.0]: https://github.com/ikun-ikun1/AgentKernel/releases/tag/v0.5.0
[0.4.0]: https://github.com/ikun-ikun1/AgentKernel/releases/tag/v0.4.0
[0.3.1]: https://github.com/ikun-ikun1/AgentKernel/releases/tag/v0.3.1
[0.3.0]: https://github.com/ikun-ikun1/AgentKernel/releases/tag/v0.3.0
[0.2.0]: https://github.com/ikun-ikun1/AgentKernel/releases/tag/v0.2.0
[0.1.0]: https://github.com/ikun-ikun1/AgentKernel/releases/tag/v0.1.0
