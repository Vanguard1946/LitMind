"""Library selection and re-entrant interprocess maintenance lock."""

import json
import os
import sqlite3
import sys
from contextlib import closing, contextmanager
from functools import wraps
from pathlib import Path
from threading import local
from uuid import uuid4

from .errors import Conflict
from .originals import linked, safe_file

ROOT = Path(__file__).resolve().parents[1]
FROZEN = getattr(sys, "frozen", False)
PROGRAM = Path(sys.executable).resolve().parent if FROZEN else ROOT
_guard = local()


def settings():
    if FROZEN:
        return safe_file(safe_file(PROGRAM, "config"), "library.json")
    return Path(os.getenv("LITMIND_CONFIG_DIR") or PROGRAM / "config") / "library.json"


def configured(*, desktop=False):
    path = settings()
    env = os.getenv("LITMIND_HOME")
    if FROZEN and not path.exists():
        raise ValueError("请先在桌面窗口打开已有文献库，或创建新库")
    if not path.exists() and env:
        return env
    if not path.exists():
        path = PROGRAM / "litmind.local.json"
    if not path.is_file():
        raise ValueError("请选择已有文献库，或明确创建新库")
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))["home"]
        if not isinstance(value, str) or not value.strip():
            raise ValueError
    except (KeyError, TypeError, ValueError) as e:
        raise ValueError("文献库配置不可读，请重新选择") from e
    if env and not desktop and location(value) != location(env):
        raise Conflict("LITMIND_HOME 与当前库不一致，请核对 AI 客户端配置并重新连接")
    return value


def check_development_path(path):
    """Block accidental source access before opening, creating or migrating a library."""
    if FROZEN:
        return
    policy = PROGRAM / "config" / "protected-libraries.json"
    try:
        entries = json.loads(policy.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return
    except ValueError as exc:
        raise ValueError("无法读取开发隔离配置 protected-libraries.json") from exc
    if not isinstance(entries, list) or not all(
        isinstance(item, str) and Path(item).is_absolute() for item in entries
    ):
        raise ValueError("protected-libraries.json 需要填写正式库绝对路径列表")
    for item in entries:
        protected = Path(item).resolve()
        if path.is_relative_to(protected) or protected.is_relative_to(path):
            raise ValueError("源码版禁止使用受保护的正式库，请选择独立的开发库")


def location(home):
    path = Path(home).expanduser()
    if not path.is_absolute() or linked(path):
        raise ValueError("请选择文献库根目录的绝对路径，不能使用链接")
    path = path.resolve()
    check_development_path(path)
    if path.is_relative_to(PROGRAM) or PROGRAM.is_relative_to(path):
        raise ValueError("文献库与软件目录不能相互包含")
    return path


def atomic_json(path, data):
    part = safe_file(path.parent, uuid4().hex + ".part")
    try:
        with part.open("x", encoding="utf8") as out:
            json.dump(data, out, ensure_ascii=False)
            out.flush()
            os.fsync(out.fileno())
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


@contextmanager
def locked(folder):
    # A separate, empty SQLite file provides an OS lock across web, MCP and CLI.
    # Never replace or remove the lock file. SQLite releases it on process exit.
    path = safe_file(folder, ".litmind-lock")
    held = vars(_guard).setdefault("held", set())
    if path in held:
        yield
        return
    with closing(sqlite3.connect(path, timeout=10)) as gate:
        try:
            gate.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            raise Conflict("文献库正在维护或被占用，请稍后重试") from exc
        held.add(path)
        try:
            yield
        finally:
            held.remove(path)


def guarded(func):
    @wraps(func)
    def run(lib, *args, **kwargs):
        with locked(lib.base / "03_数据库"):
            lib.ensure_active()
            return func(lib, *args, **kwargs)

    return run


def program_dirs():
    for name in ("config", "cache", "logs"):
        folder = settings().parent if name == "config" else safe_file(PROGRAM, name)
        folder.mkdir(parents=True, exist_ok=True)
        writable(folder)


def writable(folder):
    path = safe_file(folder, uuid4().hex + ".probe")
    with path.open("xb"):
        pass
    path.unlink()
