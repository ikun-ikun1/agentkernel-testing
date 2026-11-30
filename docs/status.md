# AgentKernel 项目状态（单一事实源）

> 更新时间：2026-12-01 · 维护者：ikun-ikun1
> 本页只放「当前是什么状态」；标准与阈值见 [production-standard.md](./production-standard.md)，逐项差距见 [production-standard-gap.md](./production-standard-gap.md)。

## 1. 一眼结论

| 维度 | 状态 | 证据 |
|---|---|---|
| 定位 | Python CLI Agent Runtime 研究原型（个人作品），按可上生产的工程标准建设 | 边界见 [technical-scope-and-boundary.md](./technical-scope-and-boundary.md) |
| 架构 | **A0–A7 完成**：外围分层 + LLM 端口注入 + Agent 184 行 facade + 端口取舍 + 架构图；v0.4.0 旧 shim 已删除（Breaking），canonical 路径为唯一入口 | [ADR-003](./Addendum/adr-003-production-architecture.md) |
| 测试 | **244 个测试**（34 个测试文件）；无 MySQL DSN `226 passed / 18 skipped`，有 MySQL 8 `243 passed / 1 skipped`（live）；覆盖率 **84.84%**（`--cov-fail-under=80` 门槛）；数据代表性用例见 `tests/test_data_representativeness.py` | `pytest -q`；CI workflow 用 `grep SKIPPED` 强制 0 skip |
| 评测 | `make eval` → **50/50**（mock）；P0-2 → **首轮 23/24，澄清 1 条歧义任务后 24/24**；成功率 **100%（仅限澄清后任务集）**，工具/参数 100%，p95 **1769.88ms**，成本 **$0.006988** | [eval-live-20261031.md](./reports/eval-live-20261031.md) |
| 真实模型 | 历史证据：8 次冒烟 + P0-2 24 条任务，成本 **$0.006988**（单次上限 $1）。**Key 由使用者自带**，项目不代持；本地无 Key 时 live 用例按 skip 处理并给出原因 | [eval-live-20261031.md](./reports/eval-live-20261031.md) |
| CI | GitHub Actions 4 个 job：`test`（MySQL 8 service）、`eval-minimal`、`security`（gitleaks/semgrep/pip-audit）、`docker` | [CI](https://github.com/ikun-ikun1/agentkernel-testing/actions/workflows/ci.yml) |
| 镜像 | 多阶段、非 root（uid 10001）、310MB、体积门禁 <400MB | `make docker-smoke` |
| 数据层 | MySQL 8 为事实源；SQLite 仅测试适配器；Alembic 迁移 0001/0002/0003（0003：时间列 `String(64)` → `DATETIME(6)`） | `make check` + `test_migrations.py` |
| 观测 | JSONL 12 核心 + 条件字段（含审批/幂等审计）、trace/span 树、token/成本、`make report/trace/prune` | [production-standard.md §4.2](./production-standard.md) |

## 2. 测试与门禁

```bash
make check        # lint + format-check + mypy + pytest(排除 live) + eval(50 条 mock)
make report       # 从 JSONL 生成 SLO 周报（docs/reports/）
make trace        # 按 trace_id 打印 span 树
make prune        # 日志 14 天 / DB 90 天（支持 dry-run）
make test-live    # 真实 API 冒烟：1 次调用（需 AGENTKERNEL_LIVE_API=1 与 DEEPSEEK_API_KEY）
make security     # gitleaks + semgrep（离线）
make coverage     # 覆盖率报告；有 DSN 时自动 --cov-fail-under=80（CI 门槛）
make eval-live    # golden set 20 条真实调用（需 DEEPSEEK_API_KEY）
make eval-live-p02 # P0-2 24 条真实任务 + JSON/MD 报告（成本上限 $1）
make audit        # pip-audit 审计 lock 依赖（需网络）
make docker-smoke # 构建镜像并跑启动 smoke（只证明能启动）
```

| 门禁 | 阈值（项目级） | 当前 |
|---|---|---|
| 可重复 | `uv.lock` + `.python-version` + `make sync` + 镜像 digest | ✅ 全部：MySQL/Python 基础镜像已 pin docker.io manifest digest（G-45/G-46）；默认口令已清理（G-06） |
| 可观测 | JSONL 12 核心 + 条件字段 + span + 成本 + 周报 + OTLP | ✅ 审批/幂等审计字段（decision/reviewer/key/timestamp/summary）；可选 OTLP/HTTP 导出；周报仍手动 |
| 可回滚 | 迁移 expand-only + downgrade 往返 + 备份/恢复演练 + tag/wheel | ✅ `v0.5.0` tag + wheel（干净 venv 安装/CLI smoke EXIT=0；v0.4.0 为 Breaking：删除 shim，回滚仍可切 `v0.2.0`/`v0.3.1`/`v0.4.0`）；`make backup` / `make restore-drill` 最新演练 PASS（报告见 [reports/restore-drill-20261029.md](./reports/restore-drill-20261029.md)） |
| 可控制 | MCP profile + 文档根/env 白名单 + 会话预算 + 写工具审批/应用层路径约束 | ✅ 会话预算；内置 `write_workspace_file` 的 y/N 审批 + realpath/大小限制 + 单进程幂等（跨进程未做）；MCP 工具审批 P1；非 OS 级沙箱 |
| 可验证 | 0 skip、迁移往返、真实 MySQL、覆盖率 84% + 80%、golden set 50、三类扫描、fuzz 语料 | ✅ 500 条坏 JSON + 100 条非法帧（0 崩溃/0 挂起），G-33 完成 |
| 可运维 | runbook / doctor / 定期恢复演练 | ✅ runbook 6 场景 + `make doctor` 7 项 + [CHANGELOG](../CHANGELOG.md) + `v0.5.0` tag + [首次事故复盘](./reports/incident-20261030-schema-drift.md) |

## 3. 批一交付（P0-1 ~ P0-5）

| 项 | 内容 | 状态 |
|---|---|---|
| P0-1 | `uv.lock`、`.python-version`、`Makefile`、ruff I001 | ✅ 已合并 |
| P0-2 | GitHub Actions（MySQL service、0 skip 强制） | ✅ 已合并 |
| P0-3 | 多阶段 Dockerfile、非 root、体积门禁 | ✅ 已合并 |
| P0-4 | JSONL 日志、trace/turn、token/成本、写库脱敏 | ✅ 已合并 |
| P0-4b | span 树、`duration_ms` 迁移、prune、周报索引、真实 API 验证 | ✅ 已合并 |
| P0-5 | MCP profile、文档根 realpath、DSN 脱敏、MySQL 绑回环 | ✅ 已合并（PR #5） |

## 4. 未完成与风险（Top）

| # | 项 | 影响 | 计划 |
|---|---|---|---|
| — | 无 P0/P1 阻塞 | — | 维护/性能/新功能 |

## 5. 文档地图

| 想知道什么 | 看哪里 |
|---|---|
| 现状与数字 | 本页 |
| 生产标准、SLO、门禁阈值 | [production-standard.md](./production-standard.md) |
| 逐项差距与优先级 | [production-standard-gap.md](./production-standard-gap.md) |
| 架构与数据流 | [architecture.png](./architecture.png) / [architecture.mmd](./architecture.mmd) |
| 生产问题叙事 | [production-problems.md](./production-problems.md) |
| 架构目标与重构 ADR | [Addendum/adr-003-production-architecture.md](./Addendum/adr-003-production-architecture.md) |
| 项目背景与边界 | [project-background.md](./project-background.md) / [technical-scope-and-boundary.md](./technical-scope-and-boundary.md) |
| 测试策略 | [test-strategy.md](./test-strategy.md)（风险矩阵 / 分层 / 数据代表性 / 退出标准） |
| 数据库决策 | [Addendum/adr-001-mysql-primary-storage.md](./Addendum/adr-001-mysql-primary-storage.md) |
| 维护手册（冻结） | [maintenance.md](./maintenance.md) |
| 事故处置与复盘 | [runbook.md](./runbook.md) / [首次复盘](./reports/incident-20261030-schema-drift.md) |
| 变更记录 | [CHANGELOG.md](../CHANGELOG.md) |
| 历史里程碑（2026-09） | [milestone-1](./milestone-1-kernel.md) / [milestone-2](./milestone-2-mcp.md) / [milestone-3](./milestone-3-deliverables.md) |

## 6. 复现命令

```bash
uv sync --frozen --extra dev --extra mysql --extra pdf
make check
AGENTKERNEL_MYSQL_TEST_DSN='mysql+pymysql://agentkernel:***@127.0.0.1:3306/agentkernel_test' \
  .venv/bin/python -m pytest -q      # 221 passed / 6 skipped（无 DSN）；覆盖率 84.87%（CI，含 MySQL 集成）
```
