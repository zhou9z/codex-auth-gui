"""工作区备份/恢复核心逻辑测试（全部在临时目录的模拟工作区中执行）。"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import threading
from pathlib import Path

import pytest

from app.core.backup import (
    WorkspaceBackupManager,
    _sqlite_quick_check,
    is_protected_relpath,
    text_contains_secrets,
)
from app.core.errors import BackupCancelled, BackupError
from tests.conftest import build_fake_codex_home


def test_protected_relpaths():
    protected = [
        "auth.json",
        "auth.json.bak-20260101",
        "accounts/abc.auth.json",
        "registry.json",
        ".sandbox-secrets/token.txt",
        ".sandbox/x",
        "auth.lock",
        "state_5.sqlite-wal",
        "state_5.sqlite-shm",
        "config.toml.bak-20261027-relay",
        "../escape.txt",
        "/absolute/path",
        "C:/Windows/file",
        "cache/x.json",
        "backups/x",
        "",
    ]
    for rel in protected:
        assert is_protected_relpath(rel) is True, rel
    allowed = [
        "sessions/2026/12/rollout-a.jsonl",
        "archived_sessions/old.jsonl",
        "session_index.jsonl",
        "config.toml",
        "AGENTS.md",
        "state_5.sqlite",
        "sqlite/codex.db",
    ]
    for rel in allowed:
        assert is_protected_relpath(rel) is False, rel


def test_secret_detection():
    assert text_contains_secrets('ANTHROPIC_AUTH_TOKEN = "abc"') is True
    assert text_contains_secrets('experimental_bearer_token = "abc"') is True
    assert text_contains_secrets('OPENAI_API_KEY="sk-123"') is True
    assert text_contains_secrets('password = "x"') is True
    assert text_contains_secrets('CLAUDE_CODE_MAX_CONTEXT_TOKENS = "1048576"') is False
    assert text_contains_secrets('model = "gpt-x"\nsandbox_mode = "danger-full-access"') is False
    assert text_contains_secrets('note = "sk-1234567890abcdefghij"') is True
    assert text_contains_secrets("# ANTHROPIC_AUTH_TOKEN = ignored") is False
    assert text_contains_secrets("") is False


def test_scan_categories_detects_workspace_and_secrets(tmp_path):
    home = build_fake_codex_home(tmp_path / "home", secret_config=True)
    manager = WorkspaceBackupManager(home, tmp_path / "backups")
    infos = {info.id: info for info in manager.scan_categories()}
    assert infos["sessions"].file_count == 3
    assert infos["sessions"].total_bytes > 0
    assert infos["sessions"].default_selected is True
    assert infos["state_databases"].file_count == 2
    assert infos["session_index"].file_count == 2
    assert infos["config"].available is True
    assert infos["config"].file_count == 2
    assert infos["config"].contains_secrets is True
    assert infos["config"].default_selected is False
    assert infos["config"].warning is not None
    # 敏感文件不计入任何类别
    all_items = []
    for info in infos.values():
        all_items.extend(manager._collect_category(info.id)[0])
    relpaths = {item.relpath for item in all_items}
    for bad in ("auth.json", "accounts/abc.auth.json", "registry.json", "logs_2.sqlite", ".sandbox-secrets/secret.txt"):
        assert bad not in relpaths


def test_scan_clean_config_is_selected_by_default(tmp_path):
    home = build_fake_codex_home(tmp_path / "home", secret_config=False)
    manager = WorkspaceBackupManager(home, tmp_path / "backups")
    infos = {info.id: info for info in manager.scan_categories()}
    assert infos["config"].contains_secrets is False
    assert infos["config"].default_selected is True
    assert infos["config"].warning is None


def test_create_backup_excludes_sensitive_and_secret_config(tmp_path):
    home = build_fake_codex_home(tmp_path / "home", secret_config=True)
    manager = WorkspaceBackupManager(home, tmp_path / "backups")
    record = manager.create_backup()
    assert record.categories == ("sessions", "state_databases", "session_index")
    backup_dir = Path(record.path)
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["format_version"] == 1
    assert manifest["app"] == "CodexAuthGUI"
    assert manifest["excluded_sensitive"]
    paths = {entry["path"] for entry in manifest["files"]}
    assert "sessions/2026/12/rollout-a.jsonl" in paths
    assert "archived_sessions/old.jsonl" in paths
    assert "state_5.sqlite" in paths
    assert "sqlite/codex.db" in paths
    assert "session_index.jsonl" in paths
    assert "config.toml" not in paths  # 含密钥，默认取消勾选
    for bad in ("auth.json", "accounts/abc.auth.json", "registry.json", "logs_2.sqlite", ".sandbox-secrets/secret.txt"):
        assert bad not in paths
    backup_files = {
        p.relative_to(backup_dir / "files").as_posix()
        for p in (backup_dir / "files").rglob("*")
        if p.is_file()
    }
    assert backup_files == paths
    assert not any("auth" in f or "registry" in f or "accounts" in f for f in backup_files)
    assert record.file_count == len(manifest["files"])
    assert record.size_bytes == manifest["total_bytes"] > 0


def test_create_backup_with_explicit_config_opt_in(tmp_path):
    home = build_fake_codex_home(tmp_path / "home", secret_config=True)
    manager = WorkspaceBackupManager(home, tmp_path / "backups")
    record = manager.create_backup(category_ids=["config"])
    manifest = json.loads((Path(record.path) / "manifest.json").read_text(encoding="utf-8"))
    paths = {entry["path"] for entry in manifest["files"]}
    assert paths == {"config.toml", "AGENTS.md"}
    preview = manager.preview_restore(record.path)
    assert any("配置文件" in warning for warning in preview.warnings)


def test_create_backup_rejects_empty_selection(tmp_path):
    home = build_fake_codex_home(tmp_path / "home")
    manager = WorkspaceBackupManager(home, tmp_path / "backups")
    with pytest.raises(BackupError):
        manager.create_backup(category_ids=[])
    with pytest.raises(BackupError):
        manager.create_backup(category_ids=["unknown"])


def test_verify_backup_ok_and_tamper(tmp_path):
    home = build_fake_codex_home(tmp_path / "home")
    manager = WorkspaceBackupManager(home, tmp_path / "backups")
    record = manager.create_backup(category_ids=["sessions", "state_databases", "session_index"])
    result = manager.verify_backup(record.path)
    assert result.ok is True
    assert result.checked_files == result.total_files == record.file_count
    assert result.issues == ()

    backup_dir = Path(record.path)
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    sqlite_entries = [entry for entry in manifest["files"] if entry["kind"] == "sqlite"]
    assert sqlite_entries and all(entry["quick_check"] == "ok" for entry in sqlite_entries)
    target = backup_dir / "files" / manifest["files"][0]["path"]
    original = target.read_bytes()

    target.write_bytes(original + b"tampered")
    tampered = manager.verify_backup(record.path)
    assert tampered.ok is False
    assert any("不一致" in issue or "SHA-256" in issue for issue in tampered.issues)
    target.write_bytes(original)
    assert manager.verify_backup(record.path).ok is True

    extra = backup_dir / "files" / "sessions" / "extra.txt"
    extra.write_text("x", encoding="utf-8")
    extra_result = manager.verify_backup(record.path)
    assert extra_result.ok is False
    assert any("清单之外" in issue for issue in extra_result.issues)
    extra.unlink()
    assert manager.verify_backup(record.path).ok is True

    target.unlink()
    missing = manager.verify_backup(record.path)
    assert missing.ok is False
    assert any("缺失" in issue for issue in missing.issues)


def test_verify_corrupt_manifest(tmp_path):
    home = build_fake_codex_home(tmp_path / "home")
    manager = WorkspaceBackupManager(home, tmp_path / "backups")
    bad_dir = tmp_path / "backups" / "broken"
    bad_dir.mkdir(parents=True)
    (bad_dir / "manifest.json").write_text("{broken", encoding="utf-8")
    result = manager.verify_backup(bad_dir)
    assert result.ok is False
    assert result.issues
    assert manager.list_backups() == []


def test_list_backups_records(tmp_path):
    home = build_fake_codex_home(tmp_path / "home")
    manager = WorkspaceBackupManager(home, tmp_path / "backups")
    assert manager.list_backups() == []
    first = manager.create_backup(category_ids=["sessions"])
    second = manager.create_backup(category_ids=["state_databases"], notes="第二次备份")
    records = manager.list_backups()
    assert len(records) == 2
    by_id = {record.id: record for record in records}
    assert by_id[first.id].categories == ("sessions",)
    assert by_id[second.id].notes == "第二次备份"
    assert by_id[second.id].app_version == "1.3.0"
    assert records[0].created_at >= records[1].created_at
    # 非备份目录被忽略
    (tmp_path / "backups" / "random_dir").mkdir()
    assert len(manager.list_backups()) == 2


def test_sqlite_backup_captures_uncheckpointed_wal(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    db = home / "state_9.sqlite"
    con = sqlite3.connect(str(db))
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_autocheckpoint=0")
    con.execute("create table t(x)")
    con.executemany("insert into t values (?)", [(i,) for i in range(500)])
    con.commit()
    wal_path = Path(str(db) + "-wal")
    assert wal_path.exists() and wal_path.stat().st_size > 0
    try:
        manager = WorkspaceBackupManager(home, tmp_path / "backups")
        record = manager.create_backup(category_ids=["state_databases"])
    finally:
        con.close()
    backup_db = Path(record.path) / "files" / "state_9.sqlite"
    out = sqlite3.connect(str(backup_db))
    try:
        assert out.execute("select count(*) from t").fetchone()[0] == 500
    finally:
        out.close()
    manifest = json.loads((Path(record.path) / "manifest.json").read_text(encoding="utf-8"))
    entry = next(f for f in manifest["files"] if f["path"] == "state_9.sqlite")
    assert entry["kind"] == "sqlite"
    assert entry["quick_check"] == "ok"
    assert _sqlite_quick_check(backup_db) == "ok"


def test_preview_and_restore_roundtrip(tmp_path):
    home = build_fake_codex_home(tmp_path / "home")
    manager = WorkspaceBackupManager(home, tmp_path / "backups")
    record = manager.create_backup(category_ids=["sessions", "state_databases", "session_index"])
    assert manager.verify_backup(record.path).ok is True

    session_a = home / "sessions" / "2026" / "12" / "rollout-a.jsonl"
    original_a = session_a.read_text(encoding="utf-8")
    session_a.write_text("mutated", encoding="utf-8")
    archived = home / "archived_sessions" / "old.jsonl"
    original_archived = archived.read_text(encoding="utf-8")
    archived.unlink()
    extra = home / "sessions" / "2026" / "12" / "rollout-new.jsonl"
    extra.write_text("new-data", encoding="utf-8")
    con = sqlite3.connect(str(home / "state_5.sqlite"))
    con.execute("delete from items")
    con.commit()
    con.close()
    # 模拟遗留的 WAL/SHM 伴随文件（空文件为合法空 WAL）
    (home / "state_5.sqlite-wal").write_bytes(b"")
    (home / "state_5.sqlite-shm").write_bytes(b"")
    auth_before = (home / "auth.json").read_bytes()

    preview = manager.preview_restore(record.path)
    actions = {entry.relpath: entry.action for entry in preview.entries}
    assert actions["sessions/2026/12/rollout-a.jsonl"] == "overwrite"
    assert actions["sessions/2026/12/rollout-b.jsonl"] == "unchanged"
    assert actions["archived_sessions/old.jsonl"] == "new"
    assert actions["state_5.sqlite"] == "overwrite"
    assert actions["thread_history_1.sqlite"] == "overwrite"  # SQLite 快照统一按覆盖处理
    assert actions["session_index.jsonl"] == "unchanged"
    assert preview.to_add == 1
    assert preview.to_overwrite == 4
    assert preview.unchanged == 2
    assert preview.warnings == ()

    result = manager.restore_backup(record.path)
    assert result.restored_files == 5
    assert result.skipped_files == 2
    assert result.safety_backup_path is not None
    assert Path(result.safety_backup_path).is_dir()
    # 工作区已恢复
    assert session_a.read_text(encoding="utf-8") == original_a
    assert archived.read_text(encoding="utf-8") == original_archived
    con = sqlite3.connect(str(home / "state_5.sqlite"))
    try:
        assert con.execute("select value from items").fetchall() == [("alpha",)]
    finally:
        con.close()
    # 遗留 WAL/SHM 已被清理
    assert not (home / "state_5.sqlite-wal").exists()
    assert not (home / "state_5.sqlite-shm").exists()
    # 备份中不存在的额外历史文件不会被删除
    assert extra.read_text(encoding="utf-8") == "new-data"
    # 登录凭证不受任何影响
    assert (home / "auth.json").read_bytes() == auth_before
    # 恢复前安全备份保存了恢复前的状态
    safety_dir = Path(result.safety_backup_path)
    safety_manifest = json.loads((safety_dir / "manifest.json").read_text(encoding="utf-8"))
    assert safety_manifest["notes"] == "恢复前自动创建的安全备份"
    safety_paths = {entry["path"] for entry in safety_manifest["files"]}
    assert "sessions/2026/12/rollout-new.jsonl" in safety_paths
    assert "config.toml" not in safety_paths
    safety_a = safety_dir / "files" / "sessions" / "2026" / "12" / "rollout-a.jsonl"
    assert safety_a.read_text(encoding="utf-8") == "mutated"
    assert manager.verify_backup(safety_dir).ok is True


def test_restore_rejects_protected_paths_and_traversal(tmp_path):
    home = build_fake_codex_home(tmp_path / "home")
    manager = WorkspaceBackupManager(home, tmp_path / "backups")
    record = manager.create_backup(category_ids=["sessions"])
    backup_dir = Path(record.path)
    manifest_path = backup_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    first_src = backup_dir / "files" / manifest["files"][0]["path"]

    # 1) 伪造清单试图恢复 auth.json
    evil_src = backup_dir / "files" / "auth.json"
    shutil.copyfile(first_src, evil_src)
    manifest["files"].append(
        {
            "path": "auth.json",
            "size": evil_src.stat().st_size,
            "sha256": hashlib.sha256(evil_src.read_bytes()).hexdigest(),
            "kind": "file",
            "category": "sessions",
        }
    )
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    auth_before = (home / "auth.json").read_bytes()
    with pytest.raises(BackupError) as exc_info:
        manager.preview_restore(record.path)
    assert exc_info.value.code == "restore_blocked"
    with pytest.raises(BackupError) as exc_info:
        manager.restore_backup(record.path)
    assert exc_info.value.code == "restore_blocked"
    assert (home / "auth.json").read_bytes() == auth_before

    # 2) 路径穿越
    manifest["files"][-1]["path"] = "../escape.txt"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(BackupError) as exc_info:
        manager.preview_restore(record.path)
    assert exc_info.value.code == "restore_blocked"
    assert not (home.parent / "escape.txt").exists()

    # 3) 未知类别
    manifest["files"][-1]["path"] = manifest["files"][0]["path"]
    manifest["files"][-1]["category"] = "unknown_category"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(BackupError):
        manager.preview_restore(record.path)


def test_backup_cancel_cleans_partial_directory(tmp_path):
    home = build_fake_codex_home(tmp_path / "home")
    backups = tmp_path / "backups"
    manager = WorkspaceBackupManager(home, backups)
    cancel_event = threading.Event()

    def progress(p):
        if p.phase == "copy":
            cancel_event.set()

    with pytest.raises(BackupCancelled):
        manager.create_backup(category_ids=["sessions"], progress=progress, cancel_event=cancel_event)
    assert not backups.exists() or list(backups.iterdir()) == []


def test_restore_corrupted_backup_source_aborts(tmp_path):
    home = build_fake_codex_home(tmp_path / "home")
    manager = WorkspaceBackupManager(home, tmp_path / "backups")
    record = manager.create_backup(category_ids=["sessions"])
    backup_dir = Path(record.path)
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    target_backup_file = backup_dir / "files" / manifest["files"][0]["path"]
    # 篡改备份源文件但保持大小不变，使恢复时 SHA-256 校验失败
    content = target_backup_file.read_bytes()
    tampered = bytes([content[0] ^ 0xFF]) + content[1:]
    target_backup_file.write_bytes(tampered)
    session_target = home / manifest["files"][0]["path"]
    # 工作区文件与清单哈希不同，恢复流程会尝试写入备份源并校验其哈希
    session_target.write_text("changed-in-workspace", encoding="utf-8")
    before = session_target.read_bytes()
    with pytest.raises(BackupError) as exc_info:
        manager.restore_backup(record.path, create_safety_backup=False)
    assert "SHA-256" in exc_info.value.message
    assert session_target.read_bytes() == before
    # 失败的恢复不应留下临时文件
    assert not list(session_target.parent.glob("*.restore-tmp"))
