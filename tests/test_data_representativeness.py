"""数据代表性补充用例（10 条）。

动机：现有 MySQL 集成用例喂的是 `"hello"` / `"msg-1"` / `checksum="abc"` 这类
ASCII 短串、假校验值、空库迁移，只能证明「SQL 通」，证明不了业务数据模型成立。
本文件按「真实用户/真实系统会产生什么样的数据」补 10 条：字符集、字节边界、
长度边界、空值与不可见字符、时间语义、有数据迁移、多会话并发、增量入库、
中文检索引用、审计大载荷脱敏。

需要 AGENTKERNEL_MYSQL_TEST_DSN（与 tests/test_mysql_integration.py 一致）；
未设置时整体跳过。每个用例使用独立 session/doc_id 并在结束时清理。
"""

from __future__ import annotations

import hashlib
import os
import threading
from pathlib import Path

import pytest

DSN = os.environ.get("AGENTKERNEL_MYSQL_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="未配置 AGENTKERNEL_MYSQL_TEST_DSN")

REPO = Path(__file__).resolve().parents[1]


# ── 公共设施 ────────────────────────────────────────────────────────


def _alembic_config():
    from alembic.config import Config

    cfg = Config(str(REPO / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO / "migrations"))
    return cfg


def _migrate_head() -> None:
    from alembic import command

    os.environ["AGENTKERNEL_DB_URL"] = DSN
    command.upgrade(_alembic_config(), "head")


def _exec(sql: str, **params):
    """直接执行一条 SQL（用于造数/断言，走独立连接）。"""
    from sqlalchemy import create_engine, text

    engine = create_engine(DSN, future=True)
    try:
        with engine.begin() as conn:
            result = conn.execute(text(sql), params)
            return result.fetchall() if result.returns_rows else []
    finally:
        engine.dispose()


def _cleanup(session_id: str | None = None, doc_id: str | None = None) -> None:
    if session_id:
        _exec("DELETE FROM tool_logs WHERE session_id = :s", s=session_id)
        _exec("DELETE FROM messages WHERE session_id = :s", s=session_id)
        _exec("DELETE FROM sessions WHERE id = :s", s=session_id)
    if doc_id:
        _exec("DELETE FROM chunks WHERE doc_id = :d", d=doc_id)
        _exec("DELETE FROM documents WHERE doc_id = :d", d=doc_id)


@pytest.fixture(scope="module", autouse=True)
def _schema():
    _migrate_head()
    yield


@pytest.fixture()
def store():
    from agentkernel.adapters.memory.mysql_store import MySQLRuntimeStore

    s = MySQLRuntimeStore(DSN)
    s.ensure_schema()
    yield s
    s.close()


@pytest.fixture()
def kb():
    from agentkernel.adapters.knowledge.mysql_ngram import MySQLKnowledgeStore

    k = MySQLKnowledgeStore(DSN)
    k.ensure_schema()
    yield k
    k.close()


# ── 1. 字符集：4 字节 emoji + 中日韩混排 ────────────────────────────


def test_four_byte_emoji_and_mixed_cjk_roundtrip(store):
    """utf8mb4 4 字节字符必须原样往返：emoji、组合 emoji、国旗、中日韩。"""
    sid = "dr-emoji"
    _cleanup(sid)
    store.create_session(sid, "emoji 用例")
    content = "😀👨‍👩‍👧‍👦🇨🇳🇯🇵 中文 日本語 한국어 English 123 🚀"
    store.append_message(sid, "user", content)

    got = store.get_messages(sid)[0]["content"]
    assert got == content, f"utf8mb4 往返失真：{got!r}"
    assert len(content.encode("utf-8")) > len(content), "用例本身不包含多字节字符"
    _cleanup(sid)


# ── 2. 字节边界：TEXT 列的 65535 上限 ───────────────────────────────


def test_text_column_byte_boundary_65535(store):
    """content 是 TEXT（上限 65535 字节）：刚满可写，超 1 字节必须明确报错。"""
    sid = "dr-text-boundary"
    _cleanup(sid)
    store.create_session(sid, "TEXT 边界")

    ok = "a" * 65535
    store.append_message(sid, "user", ok)
    assert store.get_messages(sid)[0]["content"] == ok

    too_long = "a" * 65536
    with pytest.raises(Exception) as exc:
        store.append_message(sid, "user", too_long)
    assert "Data too long" in str(exc.value) or "1406" in str(exc.value), (
        f"超长文本没有明确报错，而是：{exc.value!r}"
    )
    _cleanup(sid)


# ── 3. 长度边界：title 255 / role 32 ────────────────────────────────


def test_title_255_and_role_32_boundaries(store):
    """title 是 String(255)、role 是 String(32)：边界值必须可控。"""
    sid = "dr-len-boundary"
    _cleanup(sid)

    title_255 = "标" * 255
    store.create_session(sid, title_255)
    assert len(store.list_sessions(limit=200)[0]["title"]) <= 255

    # role 超长走普通 INSERT，严格模式下必须报错，不能被静默截断
    with pytest.raises(Exception) as exc:
        store.append_message(sid, "r" * 33, "hi")
    assert "Data too long" in str(exc.value) or "1406" in str(exc.value)

    store.append_message(sid, "r" * 32, "hi")  # 刚好 32 字节可写
    _cleanup(sid)


def test_title_256_rejected_instead_of_silently_truncated(store):
    """标题超长必须报错，不能被 INSERT 静默截断（贴近真实生产的数据完整性要求）。"""
    from agentkernel.adapters.memory.mysql_store import MySQLStoreError

    sid = "dr-title-256"
    _cleanup(sid)
    with pytest.raises(MySQLStoreError) as exc:
        store.create_session(sid, "标" * 256)
    assert "超长" in str(exc.value)
    assert not _exec("SELECT 1 FROM sessions WHERE id = :s", s=sid), "超长标题不应该建出会话"
    _cleanup(sid)


# ── 4. 空值与不可见字符 ─────────────────────────────────────────────


def test_empty_and_invisible_content_preserved(store):
    """空串、零宽空格、全角空格、制表符：不能被 trim 或吞掉。"""
    sid = "dr-empty"
    _cleanup(sid)
    store.create_session(sid, "空值")
    cases = ["", "\u200b\u200b", "\u3000\u3000", "\t\t", " \u200b \n"]
    for c in cases:
        store.append_message(sid, "user", c)
    got = [m["content"] for m in store.get_messages(sid)]
    assert got == cases, f"不可见字符被改写：{got!r}"
    _cleanup(sid)


# ── 5. 时间语义：String(64) 跨时区字典序比较（已知缺陷，标 xfail）────


def test_timestamp_ordering_is_chronological(store):
    """时间列改成 DATETIME(6) 后：按时间比较排序，MAX(created_at) 必须是最后一条。"""
    import time as _time
    from datetime import datetime as _dt

    sid = "dr-tz"
    _cleanup(sid)
    store.create_session(sid, "时区")

    store.append_message(sid, "user", "第一条")
    _time.sleep(0.01)
    store.append_message(sid, "user", "第二条")

    rows = _exec("SELECT created_at FROM messages WHERE session_id = :s ORDER BY id", s=sid)
    stamps = [r[0] for r in rows]
    assert all(isinstance(v, _dt) for v in stamps), f"列类型不是 DATETIME：{type(stamps[0])}"
    assert stamps[0] < stamps[1], "时间没有随写入递增"

    (max_ts,) = _exec("SELECT MAX(created_at) FROM messages WHERE session_id = :s", s=sid)[0]
    assert max_ts == stamps[-1], f"MAX(created_at)={max_ts} 不是最后一条 {stamps[-1]}"
    (updated,) = _exec("SELECT updated_at FROM sessions WHERE id = :s", s=sid)[0]
    assert updated == max_ts, f"会话 updated_at={updated} 与最后消息 {max_ts} 不一致"
    _cleanup(sid)


def test_adapter_writes_utc_naive_timestamps(store):
    """适配器写入的时间必须是 UTC naive，且与当前时间一致。

    这里**不断言**「裸 SQL 写入带时区偏移时数据库会怎么解释」——那是 MySQL 与驱动
    组合的隐式行为，不同版本可能换算成 UTC 也可能截断，不适合作为跨环境断言。
    本用例只钉住我们真正能控制的东西：应用层（适配器）写入的时间值。
    """
    from datetime import UTC, datetime, timedelta

    sid = "dr-utc-write"
    _cleanup(sid)
    store.create_session(sid, "UTC 写入")

    before = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=2)
    store.append_message(sid, "user", "utc")
    after = datetime.now(UTC).replace(tzinfo=None) + timedelta(seconds=2)

    (created,) = _exec("SELECT created_at FROM messages WHERE session_id = :s", s=sid)[0]
    assert isinstance(created, datetime), f"列类型不是 DATETIME：{type(created)}"
    assert created.tzinfo is None, f"应存 UTC naive，读回却带时区：{created!r}"
    assert before <= created <= after, f"写入时间不是当前 UTC：{created} 不在 [{before}, {after}]"
    _cleanup(sid)


# ── 6. 有数据时做迁移（对应真实事故场景：半迁移旧库）─────────────────


def test_migration_roundtrip_preserves_existing_rows(store):
    """先灌 100 行再 downgrade→upgrade：数据不能丢，列要回来。"""
    from alembic import command

    sid = "dr-migrate-data"
    _cleanup(sid)
    store.create_session(sid, "迁移保留数据")
    for i in range(100):
        store.append_message(sid, "user", f"第{i}条：保留我 😀")

    cfg = _alembic_config()
    os.environ["AGENTKERNEL_DB_URL"] = DSN
    try:
        command.downgrade(cfg, "0001_initial")
        assert _exec("SELECT COUNT(*) FROM messages WHERE session_id = :s", s=sid)[0][0] == 100
        command.upgrade(cfg, "head")
        rows = _exec("SELECT content FROM messages WHERE session_id = :s ORDER BY id", s=sid)
        assert len(rows) == 100
        assert rows[0][0].startswith("第0条") and "😀" in rows[0][0]
    finally:
        command.upgrade(cfg, "head")
        _cleanup(sid)


# ── 7. 多会话交错并发：不能串会话 ───────────────────────────────────


def test_multi_session_concurrent_writes_no_crosstalk(store):
    """4 个会话 × 8 线程 × 5 条：每个会话只能看到自己的消息。"""
    sessions = [f"dr-multi-{i}" for i in range(4)]
    for sid in sessions:
        _cleanup(sid)
        store.create_session(sid, f"多会话{sid}")
    errors: list[Exception] = []

    def worker(sid: str, idx: int) -> None:
        try:
            for j in range(5):
                store.append_message(sid, "user", f"{sid}#{idx}#{j}")
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(sid, i)) for sid in sessions for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, f"并发写报错：{errors[:2]}"
    for sid in sessions:
        contents = [m["content"] for m in store.get_messages(sid)]
        assert len(contents) == 40, f"{sid} 期望 40 条，实际 {len(contents)}"
        assert all(c.startswith(f"{sid}#") for c in contents), f"{sid} 出现串会话消息"
        _cleanup(sid)


# ── 8. 增量入库：真实 SHA-256 + 变更后替换 ──────────────────────────


def test_knowledge_incremental_replace_by_real_checksum(kb):
    """checksum 用真实 SHA-256：内容不变重复入库不产生重复 chunk；变更后整体替换。"""
    from agentkernel.rag.models import Chunk

    doc_id = "dr-doc-inc"
    _cleanup(doc_id=doc_id)

    def _chunk(i: int, text: str) -> Chunk:
        return Chunk(
            chunk_id=f"{doc_id}:{i}",
            doc_name="差旅制度.md",
            text=text,
            metadata={"ordinal": i},
            source="差旅制度.md",
        )

    v1 = "差旅费需在出差结束后十五日内提交。"
    v2 = "差旅费需在出差结束后十个工作日内提交，逾期需说明原因。"
    checksum1 = hashlib.sha256(v1.encode()).hexdigest()
    checksum2 = hashlib.sha256(v2.encode()).hexdigest()

    def upsert(text: str, checksum: str, chunks: list[Chunk]) -> None:
        kb.upsert_document(
            {
                "doc_id": doc_id,
                "doc_name": "差旅制度.md",
                "source": "差旅制度.md",
                "checksum": checksum,
                "size_bytes": len(text.encode()),
                "modified_at": 0.0,
                "ingested_at": "2026-12-01T00:00:00+00:00",
                "chunk_count": len(chunks),
            },
            chunks,
        )

    upsert(v1, checksum1, [_chunk(0, v1)])
    assert kb.get_document(doc_id)["chunk_count"] == 1

    upsert(v1, checksum1, [_chunk(0, v1)])  # 同内容重复入库
    assert _exec("SELECT COUNT(*) FROM chunks WHERE doc_id = :d", d=doc_id)[0][0] == 1

    upsert(v2, checksum2, [_chunk(0, v2), _chunk(1, "第二段：补充说明")])
    doc = kb.get_document(doc_id)
    assert doc["checksum"] == checksum2 and doc["chunk_count"] == 2
    assert _exec("SELECT COUNT(*) FROM chunks WHERE doc_id = :d", d=doc_id)[0][0] == 2
    _cleanup(doc_id=doc_id)


# ── 9. 中文 ngram 检索：引用必须指向正确文档 ────────────────────────


def test_chinese_ngram_query_cites_correct_document(kb):
    """两个中文文档：查「请假」应命中请假制度并给出正确 doc_name，不能引用错文档。"""
    from agentkernel.rag.models import Chunk

    docs = {
        "dr-doc-a": (
            "差旅制度.md",
            "报销制度：差旅费需在出差结束后十五日内提交，住宿标准按城市分级。",
        ),
        "dr-doc-b": ("请假制度.md", "请假制度：年假需提前三个工作日申请，病假需提供医院证明。"),
    }
    for doc_id, (name, text) in docs.items():
        _cleanup(doc_id=doc_id)
        kb.upsert_document(
            {
                "doc_id": doc_id,
                "doc_name": name,
                "source": name,
                "checksum": hashlib.sha256(text.encode()).hexdigest(),
                "size_bytes": len(text.encode()),
                "modified_at": 0.0,
                "ingested_at": "2026-12-01T00:00:00+00:00",
                "chunk_count": 1,
            },
            [
                Chunk(
                    chunk_id=f"{doc_id}:0",
                    doc_name=name,
                    text=text,
                    metadata={"ordinal": 0},
                    source=name,
                )
            ],
        )

    results = kb.lexical_query("请假制度", limit=5)
    assert results, "中文查询没有召回任何结果（ngram 未生效？）"
    assert results[0].doc_name == "请假制度.md", f"top1 命中了 {results[0].doc_name}"
    citation = results[0].to_citation()
    assert "[来源：请假制度.md]" in citation, f"引用格式不对：{citation}"
    assert "差旅制度.md" not in citation

    for doc_id in docs:
        _cleanup(doc_id=doc_id)


# ── 10. 审计大载荷：脱敏 + 截断，不能撑爆存储 ──────────────────────


def test_audit_log_redacts_and_truncates_large_payload(store):
    """审计写入 100KB 文本 + 内嵌 API Key：必须脱敏且截断，不能整段入库。"""
    from agentkernel.utils.observability import MAX_FIELD_CHARS

    sid = "dr-audit"
    _cleanup(sid)
    store.create_session(sid, "审计大载荷")

    big = "内容" * 30000  # 约 180KB
    # 把凭据放在最前面：否则 180KB 内容会在截断时把它一起截掉，测不到脱敏
    params = {"api_key": "sk-abcdef1234567890", "path": "notes.md", "content": big}
    store.log_tool_call(sid, "write_workspace_file", params, big, True)

    rows = _exec(
        "SELECT input_json, output_json, success FROM tool_logs WHERE session_id = :s", s=sid
    )
    assert rows, "审计没写进去"
    input_json, output_json, success = rows[0]
    assert success == 1
    assert "sk-abcdef1234567890" not in input_json, "API Key 未脱敏"
    assert "sk-***" in input_json
    assert "truncated" in input_json, "超长载荷没有截断标记"
    assert len(input_json) <= MAX_FIELD_CHARS + 64, f"input_json 未截断，长度 {len(input_json)}"
    assert len(output_json) <= MAX_FIELD_CHARS + 64, f"output_json 未截断，长度 {len(output_json)}"
    _cleanup(sid)
