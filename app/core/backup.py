"""Codex 工作区本地备份与恢复。

备份范围与流程：
- 备份白名单类别中的工作区数据（历史会话、会话索引、工作区配置、状态数据库）。
- 登录凭证（auth.json、accounts/、registry.json、.sandbox-secrets 等）保留在原处，排除在备份内容之外，
  恢复时也会跳过受保护路径。
- 恢复经过预览与显式确认（由界面层保证），默认先为当前工作区创建安全备份。
- SQLite 数据库使用 SQLite 在线备份 API 获取一致性快照；恢复时同时清理旧的 -wal/-shm 文件。
- 恢复覆盖或补齐备份中列出的文件，工作区中多出来的历史文件保留在原处。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from .. import __version__
from .errors import BackupCancelled, BackupError

BACKUP_FORMAT_VERSION = 1
MANIFEST_NAME = "manifest.json"
FILES_DIR = "files"
CHUNK_SIZE = 4 * 1024 * 1024
COPYABLE_SQLITE_RE = re.compile(r"^(state|thread_history|goals|memories|turn_metadata)_[0-9]+\.sqlite$")

EXCLUDED_SENSITIVE = (
    "auth.json 及 auth.json.* 备份",
    "accounts/ 账号凭证快照",
    "registry.json 账号注册表",
    ".sandbox-secrets/ 等沙箱敏感目录",
    "*.lock 锁文件与临时文件",
)


@dataclass(frozen=True)
class CategoryDef:
    id: str
    label: str
    description: str


CATEGORY_DEFS: tuple[CategoryDef, ...] = (
    CategoryDef(
        "sessions",
        "历史会话",
        "sessions/ 与 archived_sessions/ 中的历史对话记录（rollout 文件）",
    ),
    CategoryDef(
        "state_databases",
        "状态数据库",
        "state、线程历史、目标、记忆、回合元数据等 SQLite 数据库（一致性快照）",
    ),
    CategoryDef(
        "session_index",
        "会话索引",
        "session_index.jsonl 以及 sqlite/ 下的会话目录数据库",
    ),
    CategoryDef(
        "config",
        "工作区配置",
        "config.toml 与 AGENTS.md（若检测到疑似密钥/令牌，默认不勾选）",
    ),
)
CATEGORY_IDS = tuple(defn.id for defn in CATEGORY_DEFS)
CATEGORY_BY_ID = {defn.id: defn for defn in CATEGORY_DEFS}


# ---------------------------------------------------------------------------
# 进度与结果数据结构
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class OperationProgress:
    phase: str                     # copy | sqlite | verify | restore | backup
    current_file: str = ""
    files_done: int = 0
    files_total: int = 0
    bytes_done: int = 0
    bytes_total: int = 0


ProgressCallback = Callable[[OperationProgress], None]


@dataclass(frozen=True)
class BackupItem:
    relpath: str
    kind: str  # file | sqlite
    size: int
    category: str
    source: Path = field(compare=False, repr=False)


@dataclass(frozen=True)
class CategoryInfo:
    id: str
    label: str
    description: str
    file_count: int
    total_bytes: int
    available: bool
    contains_secrets: bool
    default_selected: bool
    warning: str | None = None


@dataclass(frozen=True)
class BackupRecord:
    id: str
    path: str
    created_at: int
    size_bytes: int
    file_count: int
    categories: tuple[str, ...]
    app_version: str | None = None
    notes: str | None = None


@dataclass(frozen=True)
class VerificationResult:
    ok: bool
    checked_files: int
    total_files: int
    issues: tuple[str, ...]
    verified_at: float
    backup_path: str


@dataclass(frozen=True)
class RestoreEntry:
    relpath: str
    action: str  # new | overwrite | unchanged
    size: int
    kind: str
    category: str


@dataclass(frozen=True)
class RestorePreview:
    backup_path: str
    created_at: int
    target_home: str
    entries: tuple[RestoreEntry, ...]
    to_add: int
    to_overwrite: int
    unchanged: int
    total_bytes: int
    categories: tuple[str, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class RestoreResult:
    restored_files: int
    skipped_files: int
    safety_backup_path: str | None
    target_home: str
    categories: tuple[str, ...]


# ---------------------------------------------------------------------------
# 敏感路径与密钥检测
# ---------------------------------------------------------------------------

def normalize_relpath(rel: str) -> str:
    rel = str(rel).replace("\\", "/").strip()
    while rel.startswith("./"):
        rel = rel[2:]
    return rel


def is_protected_relpath(rel: str) -> bool:
    """判断相对路径是否属于受保护/敏感数据（备份与恢复时跳过）。"""
    rel = normalize_relpath(rel)
    if not rel:
        return True
    parts = rel.split("/")
    if rel.startswith("/") or ".." in parts or ":" in parts[0]:
        return True
    lower_parts = [p.lower() for p in parts]
    first = lower_parts[0]
    if first in {
        "accounts", ".sandbox", ".sandbox-secrets", ".sandbox-bin", ".tmp", "tmp",
        "cache", "backups", "browser", "plugins", "mcp", "node_repl", "vendor_imports",
    } or first.startswith(".sandbox"):
        return True
    if any(p == ".sandbox-secrets" for p in lower_parts):
        return True
    base = lower_parts[-1]
    if base == "auth.json" or base.startswith("auth.json."):
        return True
    if base in {"auth.lock", "registry.json", ".sqlite-maintenance.lock", "cap_sid", "installation_id"}:
        return True
    if base.endswith(".lock") or base.endswith(".guard") or base.endswith(".sqlite-wal") or base.endswith(".sqlite-shm"):
        return True
    if base.startswith("config.toml.bak") or base.startswith("..codex-global-state"):
        return True
    if base.startswith(".codex-global-state"):
        return True
    return False


_SECRET_KEY_WORDS = {
    "TOKEN", "SECRET", "SECRETS", "PASSWORD", "PASSWD", "BEARER",
    "AUTHORIZATION", "CREDENTIAL", "CREDENTIALS", "APIKEY",
}
_KEY_LINE_RE = re.compile(r"^\s*[\"']?([A-Za-z0-9_.\-]+)[\"']?\s*[=:]\s*(\S.*)$")
_INLINE_SECRET_RE = re.compile(r"(\bsk-[A-Za-z0-9_\-]{16,}|\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.)")


def key_looks_secret(key: str) -> bool:
    tokens = [t for t in re.split(r"[^A-Za-z0-9]+", key.upper()) if t]
    if any(t in _SECRET_KEY_WORDS for t in tokens):
        return True
    if "API" in tokens and "KEY" in tokens:
        return True
    return False


def text_contains_secrets(text: str) -> bool:
    """检测配置文件文本中是否含有疑似密钥/令牌字段。"""
    if not text:
        return False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _KEY_LINE_RE.match(stripped)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        if value in ("", '""', "''", "[]", "{}"):
            continue
        if key_looks_secret(key):
            return True
    if _INLINE_SECRET_RE.search(text):
        return True
    return False


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def _sha256_file(path: Path, progress: ProgressCallback | None = None, cancel_event: threading.Event | None = None) -> str:
    digest = hashlib.sha256()
    done = 0
    with open(path, "rb") as fh:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise BackupCancelled()
            chunk = fh.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
            done += len(chunk)
            if progress is not None:
                progress(OperationProgress("verify", str(path.name), 0, 0, done, 0))
    return digest.hexdigest()


def _sqlite_quick_check(path: Path) -> str:
    try:
        con = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True, timeout=5.0)
        try:
            rows = con.execute("PRAGMA quick_check").fetchall()
        finally:
            con.close()
    except sqlite3.Error as exc:
        return f"error: {exc}"
    return "; ".join(str(r[0]) for r in rows) if rows else "ok"


def _copy_stream(
    src: Path,
    dest: Path,
    progress: ProgressCallback | None,
    cancel_event: threading.Event | None,
    files_done: int,
    files_total: int,
    bytes_done: int,
    bytes_total: int,
) -> tuple[int, str]:
    """流式复制并同步计算 sha256；返回 (字节数, sha256)。"""
    digest = hashlib.sha256()
    total_copied = 0
    dest.parent.mkdir(parents=True, exist_ok=True)
    last_report = 0.0
    with open(src, "rb") as reader, open(dest, "wb") as writer:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise BackupCancelled()
            chunk = reader.read(CHUNK_SIZE)
            if not chunk:
                break
            writer.write(chunk)
            digest.update(chunk)
            total_copied += len(chunk)
            bytes_done += len(chunk)
            now = time.monotonic()
            if progress is not None and (now - last_report >= 0.08):
                progress(OperationProgress("copy", str(src.name), files_done, files_total, bytes_done, bytes_total))
                last_report = now
    try:
        shutil.copystat(src, dest, follow_symlinks=False)
    except OSError:
        pass
    if progress is not None:
        progress(OperationProgress("copy", str(src.name), files_done + 1, files_total, bytes_done, bytes_total))
    return total_copied, digest.hexdigest()


def _sqlite_backup(src: Path, dest: Path, cancel_event: threading.Event | None = None) -> str:
    """使用 SQLite 在线备份 API 生成一致性快照，返回 quick_check 结果。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    src_con: sqlite3.Connection | None = None
    dst_con: sqlite3.Connection | None = None
    try:
        try:
            src_con = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True, timeout=5.0)
            src_con.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except sqlite3.Error:
            if src_con is not None:
                src_con.close()
            src_con = sqlite3.connect(str(src), timeout=5.0)
        dst_con = sqlite3.connect(str(dest))

        def _on_progress(_status, _remaining, _total) -> None:
            if cancel_event is not None and cancel_event.is_set():
                raise BackupCancelled()

        src_con.backup(dst_con, pages=512, progress=_on_progress, sleep=0)
    except sqlite3.Error as exc:
        raise BackupError(
            f"数据库快照失败（{src.name}）。请尝试关闭 Codex 客户端后重试",
            detail=str(exc),
        ) from exc
    finally:
        if dst_con is not None:
            try:
                dst_con.close()
            except sqlite3.Error:
                pass
        if src_con is not None:
            try:
                src_con.close()
            except sqlite3.Error:
                pass
    check = _sqlite_quick_check(dest)
    if check.lower() != "ok":
        raise BackupError(f"数据库快照完整性检查未通过（{src.name}），请重试或关闭 Codex 客户端后重新备份", detail=check)
    return check


def _format_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num) < 1024 or unit == "TB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024.0
    return f"{num:.1f} TB"


def format_size(num: float | int | None) -> str:
    return _format_size(float(num or 0))


# ---------------------------------------------------------------------------
# 备份管理器
# ---------------------------------------------------------------------------

class WorkspaceBackupManager:
    def __init__(self, codex_home: Path, backup_root: Path):
        self.codex_home = Path(codex_home)
        self.backup_root = Path(backup_root)

    # -- 扫描 -------------------------------------------------------------

    def _collect_category(self, category_id: str) -> tuple[list[BackupItem], bool]:
        """返回 (items, contains_secrets)。"""
        items: list[BackupItem] = []
        contains_secrets = False
        home = self.codex_home

        def add_file(path: Path, kind: str, category: str) -> None:
            if not path.is_file() or path.is_symlink():
                return
            rel = normalize_relpath(str(path.relative_to(home)))
            if is_protected_relpath(rel):
                return
            try:
                size = path.stat().st_size
            except OSError:
                return
            items.append(BackupItem(relpath=rel, kind=kind, size=size, category=category, source=path))

        if category_id == "sessions":
            for sub in ("sessions", "archived_sessions"):
                base = home / sub
                if not base.is_dir():
                    continue
                for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
                    dirnames[:] = sorted(d for d in dirnames if not (Path(dirpath) / d).is_symlink())
                    for name in sorted(filenames):
                        add_file(Path(dirpath) / name, "file", "sessions")
        elif category_id == "state_databases":
            if home.is_dir():
                for path in sorted(home.iterdir()):
                    if path.is_file() and COPYABLE_SQLITE_RE.match(path.name):
                        add_file(path, "sqlite", "state_databases")
        elif category_id == "session_index":
            index_file = home / "session_index.jsonl"
            if index_file.is_file():
                add_file(index_file, "file", "session_index")
            sqlite_dir = home / "sqlite"
            if sqlite_dir.is_dir():
                for path in sorted(sqlite_dir.iterdir()):
                    if path.is_file() and path.suffix.lower() == ".db":
                        add_file(path, "sqlite", "session_index")
        elif category_id == "config":
            for name in ("config.toml", "AGENTS.md"):
                path = home / name
                if path.is_file() and not path.is_symlink():
                    add_file(path, "file", "config")
                    try:
                        text = path.read_text(encoding="utf-8", errors="replace")[:512 * 1024]
                    except OSError:
                        text = ""
                    if text_contains_secrets(text):
                        contains_secrets = True
        return items, contains_secrets

    def scan_categories(self) -> list[CategoryInfo]:
        infos: list[CategoryInfo] = []
        for defn in CATEGORY_DEFS:
            try:
                items, contains_secrets = self._collect_category(defn.id)
            except OSError:
                items, contains_secrets = [], False
            total = sum(item.size for item in items)
            available = len(items) > 0
            warning = None
            default_selected = available
            if contains_secrets:
                default_selected = False
                warning = "检测到疑似密钥/令牌字段，为避免敏感数据进入备份，默认不勾选"
            elif not available:
                warning = "当前工作区未找到该类别的文件"
            infos.append(
                CategoryInfo(
                    id=defn.id,
                    label=defn.label,
                    description=defn.description,
                    file_count=len(items),
                    total_bytes=total,
                    available=available,
                    contains_secrets=contains_secrets,
                    default_selected=default_selected,
                    warning=warning,
                )
            )
        return infos

    # -- 列表 -------------------------------------------------------------

    @staticmethod
    def _load_manifest(backup_dir: Path) -> dict | None:
        manifest_path = Path(backup_dir) / MANIFEST_NAME
        if not manifest_path.is_file():
            return None
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(data, dict) or data.get("format_version") != BACKUP_FORMAT_VERSION:
            return None
        if not isinstance(data.get("files"), list):
            return None
        return data

    @staticmethod
    def _record_from_manifest(backup_dir: Path, manifest: dict) -> BackupRecord:
        categories = manifest.get("categories")
        if not isinstance(categories, list):
            categories = []
        files = manifest.get("files") if isinstance(manifest.get("files"), list) else []
        total = manifest.get("total_bytes")
        if not isinstance(total, (int, float)):
            total = sum(int(f.get("size") or 0) for f in files if isinstance(f, dict))
        created = manifest.get("created_at")
        if not isinstance(created, (int, float)):
            created = int((Path(backup_dir) / MANIFEST_NAME).stat().st_mtime)
        notes = manifest.get("notes")
        return BackupRecord(
            id=Path(backup_dir).name,
            path=str(backup_dir),
            created_at=int(created),
            size_bytes=int(total),
            file_count=len(files),
            categories=tuple(str(c) for c in categories),
            app_version=str(manifest.get("app_version") or "") or None,
            notes=str(notes) if isinstance(notes, str) and notes else None,
        )

    def list_backups(self) -> list[BackupRecord]:
        if not self.backup_root.is_dir():
            return []
        records: list[BackupRecord] = []
        try:
            children = list(self.backup_root.iterdir())
        except OSError:
            return []
        for child in children:
            if not child.is_dir():
                continue
            manifest = self._load_manifest(child)
            if manifest is None:
                continue
            try:
                records.append(self._record_from_manifest(child, manifest))
            except OSError:
                continue
        records.sort(key=lambda r: (r.created_at, r.id), reverse=True)
        return records

    # -- 创建备份 ---------------------------------------------------------

    def _new_backup_dir(self) -> Path:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        candidate = self.backup_root / f"backup-{stamp}"
        suffix = 2
        while candidate.exists():
            candidate = self.backup_root / f"backup-{stamp}-{suffix}"
            suffix += 1
        return candidate

    def create_backup(
        self,
        category_ids: list[str] | tuple[str, ...] | None = None,
        progress: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
        notes: str | None = None,
    ) -> BackupRecord:
        if category_ids is None:
            infos = self.scan_categories()
            selected = [info.id for info in infos if info.default_selected]
        else:
            selected = []
            for cid in category_ids:
                if cid not in CATEGORY_BY_ID:
                    raise BackupError(f"未知的备份类别：{cid}")
                if cid not in selected:
                    selected.append(cid)
        if not selected:
            raise BackupError("未选择任何备份类别")

        items: list[BackupItem] = []
        for cid in selected:
            cat_items, _ = self._collect_category(cid)
            items.extend(cat_items)
        if not items:
            raise BackupError("所选类别中没有可备份的文件")

        files_total = len(items)
        bytes_total = sum(item.size for item in items)

        # 磁盘空间检查
        probe = self.backup_root
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        try:
            usage = shutil.disk_usage(probe)
            if usage.free < bytes_total + 8 * 1024 * 1024:
                raise BackupError(
                    f"磁盘空间不足：备份需要约 {format_size(bytes_total)}，目标磁盘可用 {format_size(usage.free)}"
                )
        except OSError:
            pass

        self.backup_root.mkdir(parents=True, exist_ok=True)
        dest_dir = self._new_backup_dir()
        files_root = dest_dir / FILES_DIR
        files_root.mkdir(parents=True, exist_ok=False)
        created_at = time.time()

        if progress is not None:
            progress(OperationProgress("backup", "准备备份…", 0, files_total, 0, bytes_total))

        manifest_files: list[dict] = []
        total_written = 0
        files_done = 0
        bytes_done = 0
        last_report = 0.0

        try:
            for item in items:
                if cancel_event is not None and cancel_event.is_set():
                    raise BackupCancelled()
                dest_file = files_root.joinpath(*item.relpath.split("/"))
                if progress is not None:
                    progress(OperationProgress("sqlite" if item.kind == "sqlite" else "copy",
                                               item.relpath, files_done, files_total, bytes_done, bytes_total))
                if item.kind == "sqlite":
                    check = _sqlite_backup(item.source, dest_file, cancel_event)
                    written, digest = _copy_and_hash_dest(dest_file, cancel_event)
                    entry = {
                        "path": item.relpath,
                        "size": written,
                        "sha256": digest,
                        "kind": "sqlite",
                        "category": item.category,
                        "quick_check": check,
                    }
                else:
                    written, digest = _copy_stream(
                        item.source, dest_file, progress, cancel_event,
                        files_done, files_total, bytes_done, bytes_total,
                    )
                    entry = {
                        "path": item.relpath,
                        "size": written,
                        "sha256": digest,
                        "kind": "file",
                        "category": item.category,
                    }
                manifest_files.append(entry)
                files_done += 1
                bytes_done += written
                total_written += written
                now = time.monotonic()
                if progress is not None and (now - last_report >= 0.08 or files_done == files_total):
                    progress(OperationProgress("copy", item.relpath, files_done, files_total, bytes_done, bytes_total))
                    last_report = now

            manifest = {
                "format_version": BACKUP_FORMAT_VERSION,
                "app": "CodexAuthGUI",
                "app_version": __version__,
                "created_at": int(created_at),
                "created_at_iso": datetime.fromtimestamp(created_at).astimezone().isoformat(timespec="seconds"),
                "source_codex_home": str(self.codex_home),
                "categories": selected,
                "excluded_sensitive": list(EXCLUDED_SENSITIVE),
                "notes": notes,
                "total_bytes": total_written,
                "files": manifest_files,
            }
            tmp_manifest = dest_dir / (MANIFEST_NAME + ".tmp")
            tmp_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp_manifest, dest_dir / MANIFEST_NAME)
            if progress is not None:
                progress(OperationProgress("done", "", files_total, files_total, bytes_done, bytes_total))
            record = self._record_from_manifest(dest_dir, manifest)
            return record
        except BaseException:
            shutil.rmtree(dest_dir, ignore_errors=True)
            raise

    # -- 校验 -------------------------------------------------------------

    def verify_backup(self, backup_path: str | Path, progress: ProgressCallback | None = None) -> VerificationResult:
        backup_dir = Path(backup_path)
        manifest = self._load_manifest(backup_dir)
        now = time.time()
        if manifest is None:
            return VerificationResult(
                ok=False, checked_files=0, total_files=0,
                issues=("无法读取备份清单 manifest.json，备份可能已损坏",),
                verified_at=now, backup_path=str(backup_dir),
            )
        files = manifest.get("files", [])
        files_root = backup_dir / FILES_DIR
        issues: list[str] = []
        checked = 0
        total = len(files)
        expected_paths: set[str] = set()

        for index, entry in enumerate(files):
            if not isinstance(entry, dict):
                issues.append(f"清单第 {index + 1} 项格式无效")
                continue
            rel = normalize_relpath(entry.get("path") or "")
            if not rel or is_protected_relpath(rel) or ".." in rel.split("/"):
                issues.append(f"清单包含不安全或受保护的路径：{rel or '（空）'}")
                continue
            expected_paths.add(rel)
            file_path = files_root.joinpath(*rel.split("/"))
            if progress is not None:
                progress(OperationProgress("verify", rel, index, total, 0, 0))
            if not file_path.is_file():
                issues.append(f"文件缺失：{rel}")
                continue
            actual_size = file_path.stat().st_size
            expected_size = entry.get("size")
            if not isinstance(expected_size, (int, float)) or actual_size != int(expected_size):
                issues.append(f"文件大小不一致：{rel}")
                continue
            try:
                digest = _sha256_file(file_path)
            except OSError as exc:
                issues.append(f"读取失败：{rel}（文件可能被占用或没有访问权限）")
                continue
            if digest != entry.get("sha256"):
                issues.append(f"SHA-256 校验失败：{rel}")
                continue
            if entry.get("kind") == "sqlite":
                check = _sqlite_quick_check(file_path)
                if check.lower() != "ok":
                    issues.append(f"数据库完整性检查失败：{rel}")
                    continue
            checked += 1

        # 检查备份目录中是否存在清单之外的多余文件
        if files_root.is_dir():
            for dirpath, _dirnames, filenames in os.walk(files_root, followlinks=False):
                for name in filenames:
                    rel = normalize_relpath(str((Path(dirpath) / name).relative_to(files_root)))
                    if rel not in expected_paths:
                        issues.append(f"发现清单之外的文件：{rel}")
        if progress is not None:
            progress(OperationProgress("done", "", total, total, 0, 0))
        return VerificationResult(
            ok=not issues,
            checked_files=checked,
            total_files=total,
            issues=tuple(issues),
            verified_at=time.time(),
            backup_path=str(backup_dir),
        )

    # -- 恢复预览 ---------------------------------------------------------

    def _validate_manifest_entries(self, backup_dir: Path, manifest: dict) -> list[dict]:
        files = manifest.get("files")
        if not isinstance(files, list):
            raise BackupError("备份清单格式无效：缺少 files 列表")
        valid: list[dict] = []
        allowed_categories = set(CATEGORY_IDS)
        for entry in files:
            if not isinstance(entry, dict):
                raise BackupError("备份清单包含无效条目")
            rel = normalize_relpath(entry.get("path") or "")
            parts = rel.split("/")
            if not rel or ".." in parts or rel.startswith("/") or ":" in parts[0]:
                raise BackupError(f"备份清单包含不安全的路径，已拒绝恢复：{rel}", code="restore_blocked")
            if is_protected_relpath(rel):
                raise BackupError(f"备份清单包含受保护的敏感路径，已拒绝恢复：{rel}", code="restore_blocked")
            category = entry.get("category")
            if category not in allowed_categories:
                raise BackupError(f"备份清单包含未知类别，已拒绝恢复：{rel}", code="restore_blocked")
            kind = entry.get("kind")
            if kind not in ("file", "sqlite"):
                raise BackupError(f"备份清单包含未知文件类型，已拒绝恢复：{rel}", code="restore_blocked")
            src = backup_dir / FILES_DIR / Path(*rel.split("/"))
            if not src.is_file():
                raise BackupError(f"备份文件缺失，无法恢复：{rel}")
            valid.append(entry)
        return valid

    def preview_restore(self, backup_path: str | Path, progress: ProgressCallback | None = None) -> RestorePreview:
        backup_dir = Path(backup_path)
        manifest = self._load_manifest(backup_dir)
        if manifest is None:
            raise BackupError("无法读取备份清单，备份可能已损坏")
        files = self._validate_manifest_entries(backup_dir, manifest)
        entries: list[RestoreEntry] = []
        to_add = to_overwrite = unchanged = 0
        total_bytes = 0
        files_root = backup_dir / FILES_DIR
        for index, entry in enumerate(files):
            rel = normalize_relpath(entry["path"])
            src = files_root.joinpath(*rel.split("/"))
            target = self.codex_home.joinpath(*rel.split("/"))
            size = int(entry.get("size") or 0)
            if progress is not None:
                progress(OperationProgress("preview", rel, index, len(files), 0, 0))
            if not target.exists():
                action = "new"
            elif not target.is_file():
                raise BackupError(f"目标路径不是普通文件，无法恢复：{rel}", code="restore_blocked")
            elif entry.get("kind") == "sqlite":
                # SQLite 快照与原数据库文件的字节布局可能不同（页整理/版本号），
                # 无法通过哈希判断是否相同，统一按“覆盖”处理（恢复时会清理旧 -wal/-shm）。
                action = "overwrite"
            else:
                action = "overwrite"
                try:
                    same_size = target.stat().st_size == size
                    if same_size and entry.get("sha256") and _sha256_file(target) == entry.get("sha256"):
                        action = "unchanged"
                except OSError:
                    action = "overwrite"
            if action == "new":
                to_add += 1
                total_bytes += size
            elif action == "overwrite":
                to_overwrite += 1
                total_bytes += size
            else:
                unchanged += 1
            entries.append(RestoreEntry(relpath=rel, action=action, size=size, kind=entry["kind"], category=entry["category"]))

        warnings: list[str] = []
        if manifest.get("categories") and "config" in manifest.get("categories", []):
            warnings.append("该备份包含工作区配置文件（config.toml / AGENTS.md），恢复会覆盖当前配置")
        created = manifest.get("created_at")
        created_at = int(created) if isinstance(created, (int, float)) else 0
        categories = manifest.get("categories")
        if not isinstance(categories, list):
            categories = []
        if progress is not None:
            progress(OperationProgress("done", "", len(files), len(files), 0, 0))
        return RestorePreview(
            backup_path=str(backup_dir),
            created_at=created_at,
            target_home=str(self.codex_home),
            entries=tuple(entries),
            to_add=to_add,
            to_overwrite=to_overwrite,
            unchanged=unchanged,
            total_bytes=total_bytes,
            categories=tuple(str(c) for c in categories),
            warnings=tuple(warnings),
        )

    # -- 恢复执行 ---------------------------------------------------------

    def restore_backup(
        self,
        backup_path: str | Path,
        progress: ProgressCallback | None = None,
        create_safety_backup: bool = True,
    ) -> RestoreResult:
        """执行恢复。调用方必须已完成预览并获得用户明确确认。"""
        backup_dir = Path(backup_path)
        manifest = self._load_manifest(backup_dir)
        if manifest is None:
            raise BackupError("无法读取备份清单，备份可能已损坏")
        files = self._validate_manifest_entries(backup_dir, manifest)
        files_root = backup_dir / FILES_DIR

        # 1) 恢复前安全备份（只读当前工作区，不改动任何现有数据）
        safety_path: str | None = None
        if create_safety_backup:
            current_infos = {info.id: info for info in self.scan_categories()}
            manifest_categories = manifest.get("categories") if isinstance(manifest.get("categories"), list) else []
            safety_categories = [c for c in manifest_categories if c in current_infos and current_infos[c].available]
            if not safety_categories:
                safety_categories = [cid for cid, info in current_infos.items() if info.available]
            if safety_categories:
                try:
                    record = self.create_backup(
                        category_ids=safety_categories,
                        notes="恢复前自动创建的安全备份",
                        progress=_wrap_phase(progress, "backup"),
                    )
                    safety_path = record.path
                except BackupError as exc:
                    raise BackupError(
                        f"恢复前自动备份当前工作区失败，已中止恢复以免数据丢失：{exc.user_message()}"
                    ) from exc
                except BackupCancelled:
                    raise BackupError("恢复前自动备份被取消，已中止恢复")

        # 2) 逐文件恢复到工作区
        self.codex_home.mkdir(parents=True, exist_ok=True)
        restored = 0
        skipped = 0
        total = len(files)
        for index, entry in enumerate(files):
            rel = normalize_relpath(entry["path"])
            src = files_root.joinpath(*rel.split("/"))
            target = self.codex_home.joinpath(*rel.split("/"))
            if progress is not None:
                progress(OperationProgress("restore", rel, index, total, 0, 0))
            expected_hash = entry.get("sha256")
            if entry.get("kind") == "file" and target.is_file() and expected_hash:
                try:
                    if target.stat().st_size == src.stat().st_size and _sha256_file(target) == expected_hash:
                        skipped += 1
                        continue
                except OSError:
                    pass
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp_fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".restore-tmp", dir=str(target.parent))
            os.close(tmp_fd)
            tmp_path = Path(tmp_name)
            try:
                _copy_stream(src, tmp_path, None, None, index, total, 0, 0)
                # 校验备份源文件哈希，防止写入损坏内容
                if expected_hash:
                    actual_hash = _copy_and_hash_dest(tmp_path, None)[1]
                    if actual_hash != expected_hash:
                        raise BackupError(f"备份文件 SHA-256 校验失败，已中止恢复：{rel}")
                if entry.get("kind") == "sqlite":
                    for suffix in ("-wal", "-shm"):
                        sidecar = Path(str(target) + suffix)
                        if sidecar.exists():
                            try:
                                sidecar.unlink()
                            except OSError:
                                pass
                os.replace(tmp_path, target)
                try:
                    shutil.copystat(src, target, follow_symlinks=False)
                except OSError:
                    pass
                restored += 1
            except BackupError:
                _silent_unlink(tmp_path)
                raise
            except OSError as exc:
                _silent_unlink(tmp_path)
                hint = f"；当前工作区的安全备份位于：{safety_path}" if safety_path else ""
                raise BackupError(f"恢复文件失败（{rel}）：文件可能被占用或没有访问权限，请重试{hint}", detail=str(exc)) from exc
        if progress is not None:
            progress(OperationProgress("done", "", total, total, 0, 0))
        categories = manifest.get("categories")
        return RestoreResult(
            restored_files=restored,
            skipped_files=skipped,
            safety_backup_path=safety_path,
            target_home=str(self.codex_home),
            categories=tuple(str(c) for c in categories) if isinstance(categories, list) else (),
        )


def _copy_and_hash_dest(path: Path, cancel_event: threading.Event | None) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as fh:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise BackupCancelled()
            chunk = fh.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


def _silent_unlink(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def _wrap_phase(progress: ProgressCallback | None, phase: str) -> ProgressCallback | None:
    if progress is None:
        return None
    return lambda p: progress(OperationProgress(phase, p.current_file, p.files_done, p.files_total, p.bytes_done, p.bytes_total))
