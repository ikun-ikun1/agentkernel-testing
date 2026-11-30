"""0003：时间列从 String(64) 改为 DATETIME(6)（统一 UTC naive）

问题：created_at / updated_at 原本是 ISO 字符串。一旦库里混入不同时区偏移
（例如 `2026-01-01T00:00:00+08:00` 与 `2025-12-31T20:00:00+00:00`），
`MAX(created_at)` 会按字典序取到「字面更大但实际更早」的值，导致
「会话 updated_at 不早于最后一条消息」的不变量失效。

修复：改用 MySQL 原生 DATETIME(6)，排序与比较交给数据库按时间语义完成；
写入侧统一使用 UTC naive 时间（见 `adapters/memory/mysql_store.py::_now`）。

数据迁移策略（不做静默换算）：
- 历史数据全部由 `_now()` 写入，格式为 `...+00:00`；
- 若检测到任何非 `+00:00` 偏移的行，迁移**直接失败并给出手工处理指引**，
  而不是猜测时区把数据悄悄改错。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision = "0003_datetime_columns"
down_revision = "0002_tool_log_duration"
branch_labels = None
depends_on = None

# (表, 列) —— 与原 schema 的 String(64) 时间列一一对应
COLUMNS: tuple[tuple[str, str], ...] = (
    ("sessions", "created_at"),
    ("sessions", "updated_at"),
    ("messages", "created_at"),
    ("tool_logs", "created_at"),
)


def _assert_all_utc(table: str, column: str) -> None:
    """历史数据必须是 UTC（+00:00）；否则拒绝迁移，避免按错误时区换算。"""
    conn = op.get_bind()
    bad = conn.execute(
        text(
            f"""
            SELECT COUNT(*) FROM `{table}`
            WHERE `{column}` IS NOT NULL
              AND CHAR_LENGTH(`{column}`) > 0
              AND `{column}` NOT LIKE '%+00:00'
            """
        )
    ).scalar_one()
    if bad:
        raise RuntimeError(
            f"{table}.{column} 有 {bad} 行不是 UTC(+00:00) 格式，拒绝自动换算。"
            "请先把这些行统一为 UTC，再重跑迁移（可参考 docs/runbook.md 场景 4）。"
        )


def _to_datetime(table: str, column: str) -> None:
    """把 UTC ISO 字符串（带可选微秒）转成 naive DATETIME。"""
    op.execute(
        f"""
        UPDATE `{table}`
        SET `{column}` = COALESCE(
                STR_TO_DATE(SUBSTRING_INDEX(`{column}`, '+', 1), '%Y-%m-%dT%H:%i:%s.%f'),
                STR_TO_DATE(SUBSTRING_INDEX(`{column}`, '+', 1), '%Y-%m-%dT%H:%i:%s')
            )
        WHERE `{column}` IS NOT NULL
          AND CHAR_LENGTH(`{column}`) > 0
        """
    )


def upgrade() -> None:
    for table, column in COLUMNS:
        _assert_all_utc(table, column)
        _to_datetime(table, column)
        op.alter_column(
            table,
            column,
            type_=mysql.DATETIME(fsp=6),
            existing_type=sa.String(64),
            existing_nullable=False,
        )


def downgrade() -> None:
    for table, column in COLUMNS:
        op.alter_column(
            table,
            column,
            type_=sa.String(64),
            existing_type=mysql.DATETIME(fsp=6),
            existing_nullable=False,
        )
        # 回退为与 `_now().isoformat()` 完全一致的形态：YYYY-MM-DDTHH:MM:SS.ffffff+00:00
        op.execute(
            f"""
            UPDATE `{table}`
            SET `{column}` = CONCAT(DATE_FORMAT(`{column}`, '%Y-%m-%dT%H:%i:%s.%f'), '+00:00')
            WHERE `{column}` IS NOT NULL
            """
        )
