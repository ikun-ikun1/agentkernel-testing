"""G-36：make doctor 的 7 项体检（不依赖真实 MySQL）。"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_doctor():
    spec = importlib.util.spec_from_file_location(
        "doctor_under_test", ROOT / "scripts" / "doctor.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclass 需要模块已注册
    spec.loader.exec_module(module)
    return module


doctor = _load_doctor()


def test_migration_heads_from_repo() -> None:
    # 不写死具体 revision：新增迁移文件不应让该测试失败。
    # 只断言"仓库里恰好一个 head"（多 head 会让 upgrade head 行为不确定）。
    heads = doctor.migration_heads()
    assert len(heads) == 1, f"应只有一个迁移 head，实际：{heads}"
    assert heads.pop().startswith("000"), "head 命名应沿用 000N 前缀"


def test_migration_verdict() -> None:
    heads = {"0002_tool_log_duration"}
    assert doctor.migration_verdict("0002_tool_log_duration", heads).status == "PASS"
    assert doctor.migration_verdict("0001_initial", heads).status == "FAIL"
    assert doctor.migration_verdict(None, heads).status == "FAIL"
    assert doctor.migration_verdict("x", set()).status == "FAIL"


def test_env_file_permissions(tmp_path: Path) -> None:
    assert doctor.check_env_file(tmp_path).status == "WARN"
    env = tmp_path / ".env"
    env.write_text("DEEPSEEK_API_KEY=sk-test\n", encoding="utf-8")
    env.chmod(0o600)
    assert doctor.check_env_file(tmp_path).status == "PASS"
    env.chmod(0o644)
    assert doctor.check_env_file(tmp_path).status == "FAIL"


def test_default_password_detection() -> None:
    assert doctor.check_default_password("sqlite:///:memory:").status == "WARN"
    weak = "mysql+pymysql://agentkernel:password@127.0.0.1:3306/db"
    assert doctor.check_default_password(weak).status == "FAIL"
    strong = "mysql+pymysql://agentkernel:Zx9%21LongPass@127.0.0.1:3306/db"
    assert doctor.check_default_password(strong).status == "PASS"


def test_cli_json_has_seven_checks() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "doctor.py"),
            "--dsn",
            "sqlite:///:memory:",
            "--json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    payload = json.loads(proc.stdout)
    assert payload["counts"]["FAIL"] == 0
    assert len(payload["checks"]) == 7
    assert {c["name"] for c in payload["checks"]} == {
        "python",
        "env",
        "deps",
        "mysql",
        "migration",
        "password",
        "disk",
    }


def test_cli_strict_fails_on_warn() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "doctor.py"),
            "--dsn",
            "sqlite:///:memory:",
            "--strict",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr


def test_default_password_missing_dependency_is_warn(monkeypatch) -> None:
    """缺 sqlalchemy 时应报 WARN（依赖缺失），不能报「DSN 无法解析」把人引错方向。"""
    import sys

    monkeypatch.setitem(sys.modules, "sqlalchemy", None)
    monkeypatch.setitem(sys.modules, "sqlalchemy.engine", None)
    monkeypatch.setitem(sys.modules, "sqlalchemy.engine.url", None)
    result = doctor.check_default_password("mysql+pymysql://a:b@127.0.0.1:3306/db")
    assert result.status == "WARN"
    assert "sqlalchemy" in result.detail
