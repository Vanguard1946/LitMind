"""Preview trusted snapshots, then restore records in one SQLite transaction."""

import hashlib
import json
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from pydantic import Field

from .errors import Conflict
from .inspection import audit, changes, validate
from .integrity import (
    DATABASE,
    MANIFEST,
    TRASH,
    check_db,
    make_backup,
    summary,
    verify_backup,
)
from .models import Record
from .originals import checksum, linked, member, safe_file
from .recycle import JOURNAL
from .workspace import atomic_json, guarded, location, locked, settings


class Recover(Record):
    file: str
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirmed: Literal[True]


class Switch(Record):
    library: str
    generation: str
    confirmed: Literal[True]


def pointer(base):
    return safe_file(safe_file(base, "03_数据库"), ".litmind-active.json")


def current(base):
    marker = pointer(base)
    if not marker.exists():
        return "original", "original"
    try:
        d = json.loads(marker.read_text(encoding="utf8"))
        if (
            not isinstance(d["library"], str)
            or not isinstance(d["generation"], str)
            or not d["generation"].strip()
        ):
            raise TypeError("当前库配置格式不正确")
        return d["library"], d["generation"]
    except (OSError, KeyError, TypeError, ValueError) as e:
        raise ValueError("当前库配置不可读，请检查数据库目录") from e


def directory(base, key):
    if key == "original":
        return base
    if not re.fullmatch(r"R-\d{8}-\d{6}-[a-f0-9]{10}", key):
        raise ValueError("无效的恢复库编号")
    home = safe_file(safe_file(base, "07_恢复库"), key)
    if not member(home, DATABASE).is_file():
        raise ValueError("恢复库不完整，停止切换")
    return home


def backup_dir(base):
    folder = safe_file(base, "05_备份")
    folder.mkdir(exist_ok=True)
    return folder


@guarded
def inventory(lib):
    folder = safe_file(lib.base, "05_备份")
    backups = []
    for path in folder.iterdir() if folder.is_dir() else ():
        if path.suffix.lower() != ".zip" or linked(path) or not path.is_file():
            continue
        stat = path.stat()
        backups.append(
            {"file": path.name, "bytes": stat.st_size, "modified": stat.st_mtime}
        )
    keys = ["original"]
    root = safe_file(lib.base, "07_恢复库")
    if root.is_dir():
        for path in sorted(root.iterdir(), reverse=True):
            if linked(path) or not path.is_dir() or path.name == "original":
                continue
            try:
                directory(lib.base, path.name)
            except ValueError:
                continue
            keys.append(path.name)
    with closing(lib.connect()) as c:
        count = summary(c)["papers"]
    return {
        "base": str(lib.base),
        "count": count,
        "backups": sorted(backups, key=lambda f: f["modified"], reverse=True),
        "folder": str(folder),
        "active": lib.active,
        "generation": lib.generation,
        "libraries": keys,
        "home": str(lib.home),
    }


def backup_path(lib, name):
    path = safe_file(safe_file(lib.base, "05_备份"), name)
    if not path.is_file() or path.suffix.lower() != ".zip":
        raise ValueError("请选择备份目录中的 ZIP 文件")
    return path


def inspect(path):
    try:
        with ZipFile(path) as z:
            if z.getinfo(MANIFEST).file_size > 64 * 1024 * 1024:
                raise ValueError("清单过大")
            names = set()
            for item in z.infolist():
                name = item.filename
                if not (
                    name in (MANIFEST, DATABASE)
                    or name.startswith("02_原文收藏/")
                    or re.fullmatch(rf"{TRASH}/L[0-9]{{6,12}}/.+", name)
                ):
                    raise ValueError("存在不属于文献库的文件")
                if (
                    name.casefold() in names
                    or any(x in ("", ".", "..") for x in name.split("/"))
                    or "\\" in name
                    or ":" in name
                ):
                    raise ValueError("备份内含重复或无效路径")
                names.add(name.casefold())
        report = verify_backup(path)
        return report
    except (
        OSError,
        KeyError,
        TypeError,
        AttributeError,
        RuntimeError,
        BadZipFile,
    ) as e:
        raise ValueError(f"备份不可读或缺少有效清单。{e}") from e


TABLES = ("papers", "reflections", "history", "reflection_history")


@contextmanager
def staged(path, folder):
    from .library import Library

    digest = checksum(path)
    report = inspect(path)
    size = report["files"][DATABASE]["bytes"]
    if shutil.disk_usage(folder).free < size * 2 + 1024**2:
        raise ValueError("临时目录空间不足")
    with tempfile.TemporaryDirectory(dir=folder, prefix="preview-") as sub:
        db = Path(sub) / "snapshot.db"
        with ZipFile(path) as z, z.open(DATABASE) as src, db.open("xb") as dst:
            shutil.copyfileobj(src, dst)
        if (
            checksum(db) != report["files"][DATABASE]["sha256"]
            or checksum(path) != digest
        ):
            raise Conflict("校验期间备份已变化")
        with closing(sqlite3.connect(db)) as c:
            c.row_factory = sqlite3.Row
            c.execute("pragma trusted_schema=off")
            version = c.execute("pragma user_version").fetchone()[0]
            if version not in range(2, 9) or (report["format"] == 2 and version != 8):
                raise ValueError("不支持的数据库版本")
            if c.execute(
                "select name from sqlite_schema where type in ('trigger','view')"
            ).fetchone():
                raise ValueError("备份含非标准数据库对象")
            try:
                with c:
                    Library.upgrade(c, version)
                meta = validate(c, report)
                if report["format"] == 1:
                    meta["uid"] = None
                stamp = (
                    report.get("created") or datetime(*archive_time(path)).isoformat()
                )
            except (
                KeyError,
                TypeError,
                AttributeError,
                IndexError,
                sqlite3.Error,
            ) as e:
                raise ValueError("备份中的数据库或清单无效") from e
            yield (
                c,
                dict(
                    file=path.name,
                    archive=digest,
                    bytes=size,
                    format=report["format"],
                    created=stamp,
                    **meta,
                ),
            )


def archive_time(path):
    with ZipFile(path) as z:
        return z.getinfo(DATABASE).date_time


def rotate(lib, key=None):
    atomic_json(
        pointer(lib.base), {"library": key or lib.active, "generation": uuid4().hex}
    )


def ensure_idle(lib):
    if any(
        safe_file(lib.db.parent, name).exists()
        for name in (JOURNAL, ".litmind-release.pending")
    ):
        raise Conflict("原库有待处理的归档或回收站操作，请先单独完成，再预览恢复")


def plan(lib, c, source, meta):
    live = summary(c)
    empty = (
        not c.execute("select id from papers limit 1").fetchone()
        and not c.execute("select paper_max from library_state").fetchone()[0]
    )
    foreign = meta["format"] == 1 or meta["uid"] != live["uid"]
    result = dict(
        **meta,
        **audit(lib, source),
        **changes(c, source),
        target=str(lib.home),
        generation=lib.generation,
        foreign=foreign,
        existing=live,
    )
    if foreign and not empty:
        result.update(
            blocked=True, reason="旧版或其他库的备份只能恢复到新建空库，原库保持不变。"
        )
    elif result["blocked"]:
        result["reason"] = "存在内容或位置冲突，请核对附件或改用空库。"
    # Bind confirmation to all live rows, even changes to an already changed card.
    h = hashlib.sha256(json.dumps(result, sort_keys=True).encode())
    for table, key in (
        ("papers", "id"),
        ("reflections", "id"),
        ("history", "paper,version"),
        ("reflection_history", "rid,version"),
        ("library_state", "singleton"),
    ):
        for row in c.execute(f"select * from {table} order by {key}"):
            h.update(repr(tuple(row)).encode())
    result["digest"] = h.hexdigest()
    return result


@guarded
def preview(lib, path):
    ensure_idle(lib)
    with staged(path, lib.temp) as (source, meta), closing(lib.connect()) as c:
        c.execute("begin")
        return plan(lib, c, source, meta)


@guarded
def check_attachments(lib):
    with closing(lib.connect()) as c:
        return audit(lib, c)


def replace_rows(c, source, before, meta):
    # Never execute SQL from the archive against the live DB. Copy named columns
    # only, keeping the target identity, indexes, and high-water marks.
    caps = []
    for db in (c, source):
        caps.append(
            db.execute("""select max(paper_max,(select coalesce(max(id),0) from papers)),
        max(reflection_max,(select coalesce(max(id),0) from reflections)) from library_state""").fetchone()
        )
    for table in reversed(TABLES):
        c.execute(f"delete from {table}")
    for table in TABLES:
        names = [r[1] for r in c.execute(f"pragma table_info({table})")]
        if set(names) != {r[1] for r in source.execute(f"pragma table_info({table})")}:
            raise ValueError("备份中的表结构不匹配")
        fields = ",".join(names)
        c.executemany(
            f"insert into {table}({fields}) values({','.join('?' for _ in names)})",
            source.execute(f"select {fields} from {table}"),
        )
    c.execute(
        "update library_state set paper_max=?,reflection_max=?,last_restore=?",
        (
            max(row[0] for row in caps),
            max(row[1] for row in caps),
            json.dumps(
                {
                    "backup": before,
                    "source": meta["archive"],
                    "time": datetime.now(UTC).isoformat(),
                }
            ),
        ),
    )
    check_db(c)


@guarded
def restore(lib, request):
    ensure_idle(lib)
    path = backup_path(lib, request.file)
    with staged(path, lib.temp) as (source, meta), closing(lib.connect()) as c, c:
        c.execute("pragma synchronous=FULL")
        c.execute("begin immediate")
        c.execute("pragma defer_foreign_keys=ON")
        view = plan(lib, c, source, meta)
        if view["digest"] != request.digest:
            raise Conflict("备份、文献库或附件已变化，请重新预览")
        if view["blocked"]:
            raise Conflict(view["reason"])
        if (
            shutil.disk_usage(lib.home).free
            < (lib.db.stat().st_size + meta["bytes"]) * 3
        ):
            raise ValueError("恢复空间不足，当前库未修改")
        before = make_backup(lib, before=True)
        # Recovery must also be able to read the safety snapshot.
        with staged(backup_path(lib, before), lib.temp) as (_, safe):
            if safe["uid"] != view["existing"]["uid"]:
                raise Conflict("恢复前快照与当前库不符")
        replace_rows(c, source, before, meta)
        # Publish invalidation before COMMIT. On a crash here, clients must
        # reconnect, but SQLite still rolls the entire uncommitted change back.
        rotate(lib)
        c.commit()
    return {"before": before, "home": str(lib.home)}


@guarded
def activate(lib, request):
    if lib.generation != request.generation or lib.active == request.library:
        raise Conflict("当前库已变更或已经在使用该库")
    ensure_idle(lib)
    target = directory(lib.base, request.library)
    if not member(target, DATABASE).is_file():
        raise ValueError("目标数据库不存在")
    marker = pointer(lib.base)
    rotate(lib, request.library)
    try:
        return type(lib)(lib.base)
    except Exception:
        atomic_json(marker, {"library": lib.active, "generation": lib.generation})
        raise


class Choose(Record):
    home: str = Field(min_length=1)
    create: bool = False
    confirmed: Literal[True]


def choose(lib, request, *, persist):
    from contextlib import ExitStack

    from .library import Library

    base = location(request.home)
    if lib and base == lib.base:
        raise Conflict("已在使用此库")
    with ExitStack() as stack:
        if persist:
            stack.enter_context(locked(settings().parent))
        if lib:
            stack.enter_context(locked(lib.base / "03_数据库"))
            lib.ensure_active()
            ensure_idle(lib)
        new = Library.create(base) if request.create else Library(base)
        stack.enter_context(locked(new.base / "03_数据库"))
        new.ensure_active()
        ensure_idle(new)
        rotate(new)
        if lib:
            rotate(lib)
        try:
            selected = Library(base)
            if persist:
                atomic_json(settings(), {"home": str(base)})
            return selected
        except Exception:
            if lib:
                atomic_json(
                    pointer(lib.base),
                    {"library": lib.active, "generation": lib.generation},
                )
            raise
