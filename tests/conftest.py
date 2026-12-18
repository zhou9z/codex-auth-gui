"""pytest 公共配置与夹具（全部使用模拟数据，不触碰真实账号凭证）。"""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

FAKE_CLI_SCRIPT = Path(__file__).resolve().parent / "fake_codex_auth.py"


def make_account_doc(
    key: str = "user-1::acct-1",
    email: str = "a@example.com",
    alias: str | None = "工作号",
    plan: str = "plus",
    active: bool = True,
    usage: dict | None = None,
    plan_expires_at: int | None = None,
    number: int = 1,
) -> dict:
    now = int(time.time())
    if usage is None:
        usage = {
            "source": "api",
            "updated_at": now - 60,
            "primary": {"used_percent": 25, "window_minutes": 300, "resets_at": now + 7200},
            "secondary": {"used_percent": 40, "window_minutes": 10080, "resets_at": now + 3 * 86400},
            "credits": {"has_credits": False, "unlimited": False, "balance": "0"},
            "reset_credits": 0,
            "reset_credit": [],
            "refresh": {"requested": True, "method": "api", "status": "ok", "http_status": None, "error_code": None},
        }
    return {
        "number": number,
        "account_key": key,
        "email": email,
        "alias": alias,
        "account_name": None,
        "plan": plan,
        "auth_mode": "chatgpt",
        "access_token_expires_at": now + 3600,
        "plan_expires_at": plan_expires_at,
        "active": active,
        "created_at": now - 86400,
        "last_used_at": now - 30,
        "usage": usage,
    }


def _iso_at(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def default_state() -> dict:
    now = int(time.time())
    work_usage = {
        "source": "api",
        "updated_at": now - 60,
        "primary": {"used_percent": 25, "window_minutes": 300, "resets_at": now + 7200},
        "secondary": {"used_percent": 40, "window_minutes": 10080, "resets_at": now + 3 * 86400},
        "credits": {"has_credits": False, "unlimited": False, "balance": "0"},
        "reset_credits": 2,
        # 故意把到期晚的排在前面，验证程序/CLI 取最早到期
        "reset_credit": [
            {"id": "credit-late", "status": "available", "expires_at": _iso_at(now + 5 * 86400), "title": "较晚"},
            {"id": "credit-soon", "status": "available", "expires_at": _iso_at(now + 2 * 86400), "title": "较早"},
        ],
        "refresh": {"requested": True, "method": "api", "status": "ok", "http_status": None, "error_code": None},
    }
    personal_usage = {
        "source": "api",
        "updated_at": now - 60,
        "primary": {"used_percent": 15, "window_minutes": 300, "resets_at": now + 7200},
        "secondary": {"used_percent": 30, "window_minutes": 10080, "resets_at": now + 3 * 86400},
        "credits": {"has_credits": False, "unlimited": False, "balance": "0"},
        "reset_credits": 0,
        "reset_credit": [],
        "refresh": {"requested": True, "method": "api", "status": "ok", "http_status": None, "error_code": None},
    }
    return {
        "active_account_key": "user-1::acct-1",
        "previous_account_key": None,
        "accounts": [
            make_account_doc(
                "user-1::acct-1", "work@example.com", "工作号", "plus", True, usage=work_usage, number=1
            ),
            make_account_doc(
                "user-2::acct-2", "personal@example.com", None, "pro", False, usage=personal_usage, number=2
            ),
            make_account_doc(
                "user-3::acct-3",
                "backup@example.com",
                "备用",
                "business",
                False,
                usage={
                    "source": "none",
                    "updated_at": None,
                    "primary": None,
                    "secondary": None,
                    "credits": None,
                    "reset_credits": None,
                    "reset_credit": None,
                    "refresh": {"requested": True, "method": "api", "status": "no_data"},
                },
                number=3,
            ),
        ],
        "behavior": {},
    }


@dataclass
class FakeCli:
    client: object
    state_path: Path
    script: Path
    env: dict

    def read_state(self) -> dict:
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def write_state(self, state: dict) -> None:
        self.state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

    def update_behavior(self, **kwargs) -> None:
        state = self.read_state()
        state.setdefault("behavior", {}).update(kwargs)
        self.write_state(state)


@pytest.fixture
def fake_cli(tmp_path) -> FakeCli:
    from app.core.cli import CliClient

    state_path = tmp_path / "fake_cli_state.json"
    state_path.write_text(json.dumps(default_state(), ensure_ascii=False), encoding="utf-8")
    env = dict(os.environ)
    env["FAKE_CLI_STATE"] = str(state_path)
    client = CliClient(
        executable=sys.executable,
        version="0.4.1",
        base_args=[str(FAKE_CLI_SCRIPT)],
        default_timeout=5.0,
        env=env,
    )
    return FakeCli(client=client, state_path=state_path, script=FAKE_CLI_SCRIPT, env=env)


def build_fake_codex_home(root: Path, *, secret_config: bool = False, wal_open_db: bool = False) -> Path:
    """构建一个包含会话、索引、配置、数据库与敏感文件的假工作区。"""
    import sqlite3

    home = Path(root)
    (home / "sessions" / "2026" / "12").mkdir(parents=True, exist_ok=True)
    (home / "archived_sessions").mkdir(exist_ok=True)
    (home / "sqlite").mkdir(exist_ok=True)
    (home / "accounts").mkdir(exist_ok=True)
    (home / ".sandbox-secrets").mkdir(exist_ok=True)

    (home / "sessions" / "2026" / "12" / "rollout-a.jsonl").write_text('{"msg":"a"}\n' * 10, encoding="utf-8")
    (home / "sessions" / "2026" / "12" / "rollout-b.jsonl").write_text('{"msg":"b"}\n' * 5, encoding="utf-8")
    (home / "archived_sessions" / "old.jsonl").write_text('{"msg":"old"}\n', encoding="utf-8")
    (home / "session_index.jsonl").write_text('{"id":"a"}\n', encoding="utf-8")
    if secret_config:
        (home / "config.toml").write_text(
            'model = "gpt-test"\nANTHROPIC_AUTH_TOKEN = "secret-token-value"\n', encoding="utf-8"
        )
    else:
        (home / "config.toml").write_text('model = "gpt-test"\n', encoding="utf-8")
    (home / "AGENTS.md").write_text("# agents\n", encoding="utf-8")

    for name in ("state_5.sqlite", "thread_history_1.sqlite"):
        con = sqlite3.connect(str(home / name))
        con.execute("create table items(id integer primary key, value text)")
        con.execute("insert into items values (1, 'alpha')")
        con.commit()
        con.close()
    con = sqlite3.connect(str(home / "sqlite" / "codex.db"))
    con.execute("create table catalog(id integer primary key, title text)")
    con.execute("insert into catalog values (1, 'chat')")
    con.commit()
    con.close()

    # 敏感文件：永远不应进入备份或恢复
    (home / "auth.json").write_text('{"tokens":{"access_token":"SECRET_AUTH_TOKEN"}}', encoding="utf-8")
    (home / "auth.json.bak-20260101").write_text("{}", encoding="utf-8")
    (home / "accounts" / "abc.auth.json").write_text('{"token":"SECRET_ACCOUNT"}', encoding="utf-8")
    (home / "registry.json").write_text('{"accounts":[]}', encoding="utf-8")
    (home / ".sandbox-secrets" / "secret.txt").write_text("SECRET", encoding="utf-8")
    (home / "auth.lock").write_text("", encoding="utf-8")
    (home / "config.toml.bak-old").write_text("old", encoding="utf-8")
    (home / "logs_2.sqlite").write_text("not backed up", encoding="utf-8")

    if wal_open_db:
        wal_db = home / "state_wal.sqlite"
        con = sqlite3.connect(str(wal_db))
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA wal_autocheckpoint=0")
        con.execute("create table wal_items(id integer primary key, value text)")
        con.execute("insert into wal_items values (1, 'in-wal')")
        con.commit()
        # 故意保持连接打开，使数据仍留在 -wal 文件中
        _keepalive.append(con)
    return home


_keepalive: list = []


@pytest.fixture
def codex_home(tmp_path):
    _keepalive.clear()
    home = build_fake_codex_home(tmp_path / "codexhome")
    yield home
    for con in _keepalive:
        try:
            con.close()
        except Exception:  # noqa: BLE001
            pass
    _keepalive.clear()
