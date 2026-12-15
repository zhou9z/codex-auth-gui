#!/usr/bin/env python3
"""测试用 codex-auth CLI 模拟器：遵循 docs/json-api.md 的 JSON 契约。

通过环境变量 FAKE_CLI_STATE 指向包含账号与行为开关的 JSON 状态文件。
"""

from __future__ import annotations

import copy
import json
import os
import sys
import time
from pathlib import Path

VERSION = os.environ.get("FAKE_CLI_VERSION", "codex-auth 0.4.1")
STATE_PATH = Path(os.environ["FAKE_CLI_STATE"])


def load_state() -> dict:
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def save_state(state: dict) -> None:
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def emit(doc: dict, exit_code: int = 0) -> None:
    print(json.dumps(doc, ensure_ascii=False))
    sys.exit(exit_code)


def err(code: str, message: str, exit_code: int = 1, extra: dict | None = None) -> None:
    error = {"code": code, "message": message}
    if extra:
        error.update(extra)
    emit({"schema_version": 1, "error": error}, exit_code)


def public_account(account: dict, active_key: str | None) -> dict:
    out = {k: v for k, v in account.items() if not k.startswith("_")}
    out["active"] = account["account_key"] == active_key
    return out


def find_account(state: dict, selector: str) -> dict | None:
    for account in state["accounts"]:
        if account["account_key"] == selector or account.get("alias") == selector or account.get("email") == selector:
            return account
    return None


def main() -> None:
    args = sys.argv[1:]
    if "--version" in args or "-V" in args:
        print(VERSION)
        return
    state = load_state()
    behavior = state.get("behavior", {}) or {}
    if behavior.get("sleep"):
        time.sleep(float(behavior["sleep"]))
    if behavior.get("garbage_stdout"):
        print("not a json document")
        return
    if behavior.get("crash"):
        print("simulated crash", file=sys.stderr)
        sys.exit(1)
    if behavior.get("usage_error"):
        print("error: unexpected argument '--json' found", file=sys.stderr)
        sys.exit(2)
    if "schema_version" in behavior:
        print(json.dumps({"schema_version": behavior["schema_version"], "command": "list", "accounts": []}))
        return
    if not args:
        print("usage: codex-auth <command>", file=sys.stderr)
        sys.exit(2)

    cmd = args[0]
    if cmd == "list":
        mode = "local" if "--skip-api" in args else "api"
        if mode == "api" and behavior.get("list_api_error"):
            err(behavior["list_api_error"], f"simulated api error {behavior['list_api_error']}")
        active_key = state.get("active_account_key")
        accounts = [public_account(a, active_key) for a in state["accounts"]]
        emit({
            "schema_version": 1,
            "command": "list",
            "active_account_key": active_key,
            "accounts": accounts,
        })
    elif cmd == "switch":
        query = args[1] if len(args) > 1 else ""
        target = find_account(state, query)
        if target is None:
            err("account_not_found", f'no account matches "{query}"')
        previous = state.get("active_account_key")
        if previous and previous != target["account_key"]:
            state["previous_account_key"] = previous
        state["active_account_key"] = target["account_key"]
        save_state(state)
        emit({
            "schema_version": 1,
            "command": "switch",
            "switched_to": public_account(target, target["account_key"]),
            "daemon": state.get("daemon", "reloaded"),
        })
    elif cmd == "-":
        previous = state.get("previous_account_key")
        if not previous:
            err("no_previous_account", "no previous account recorded")
        target = find_account(state, previous)
        if target is None:
            err("no_previous_account", "previous account was removed")
        current = state.get("active_account_key")
        state["active_account_key"] = previous
        state["previous_account_key"] = current
        save_state(state)
        emit({
            "schema_version": 1,
            "command": "switch",
            "switched_to": public_account(target, previous),
            "daemon": "reloaded",
        })
    elif cmd == "remove":
        if "--json" not in args:
            print("usage error", file=sys.stderr)
            sys.exit(2)
        selectors = [a for a in args[1:] if not a.startswith("--")]
        removed = []
        missing = []
        for selector in selectors:
            target = find_account(state, selector)
            if target is None:
                missing.append(selector)
            else:
                removed.append(target)
        if missing:
            err("selector_resolution_failed", "one or more selectors could not be resolved")
        removed_keys = {r["account_key"] for r in removed}
        state["accounts"] = [a for a in state["accounts"] if a["account_key"] not in removed_keys]
        if state.get("active_account_key") in removed_keys:
            state["active_account_key"] = state["accounts"][0]["account_key"] if state["accounts"] else None
        save_state(state)
        emit({
            "schema_version": 1,
            "command": "remove",
            "removed": [public_account(r, state.get("active_account_key")) for r in removed],
            "new_active_account_key": state.get("active_account_key"),
        })
    elif cmd == "alias":
        if len(args) < 3 or args[1] not in ("set", "clear"):
            print("usage error", file=sys.stderr)
            sys.exit(2)
        sub = args[1]
        selector = args[2]
        target = find_account(state, selector)
        if target is None:
            print(f'error: no account matches "{selector}"', file=sys.stderr)
            sys.exit(1)
        if sub == "set":
            alias = args[3] if len(args) > 3 else ""
            if not alias or alias.isdigit() or alias.startswith(("-", ":")):
                print("error: invalid alias", file=sys.stderr)
                sys.exit(1)
            target["alias"] = alias
            save_state(state)
            print(f"Alias set: {alias}")
        else:
            target.pop("alias", None)
            save_state(state)
            print("Alias cleared")
    elif cmd == "login":
        if behavior.get("login_fail"):
            print("Login failed: simulated failure", flush=True)
            sys.exit(int(behavior.get("login_exit_code", 1)))
        print("Open https://example.com/device and enter code ABCD-1234", flush=True)
        if behavior.get("login_sleep"):
            time.sleep(float(behavior["login_sleep"]))
        if behavior.get("login_add_account"):
            new_acc = copy.deepcopy(behavior["login_add_account"])
            state["accounts"].append(new_acc)
            state["active_account_key"] = new_acc["account_key"]
            save_state(state)
        print("Successfully logged in", flush=True)
    else:
        print(f"unknown command: {cmd}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
