"""Generate synthetic v1 archives for compatibility tests only."""

import json
import sqlite3
from datetime import datetime
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from backend.integrity import (
    DATABASE,
    MANIFEST,
    _state,
    _zip_digest,
    attachments,
    storage_root,
)
from backend.originals import checksum, safe_file


class IncompleteBackup(ValueError):
    def __init__(self, name, issues):
        self.file = name
        self.issues = issues
        summary = "，".join(dict.fromkeys(i["id"] for i in issues))
        super().__init__(
            f"备份不完整，共 {len(issues)} 项异常（{summary}）。已保留抢救包 05_备份 / {name}，请查看 manifest.json。"
        )


def make_backup(lib):
    folder = safe_file(lib.base, "05_备份")
    folder.mkdir(exist_ok=True)
    base = (
        "LitMind-" + datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:10]
    )
    temp = lib.temp / (uuid4().hex + ".db")
    part = folder / (base + ".zip.part")
    report = {"format": 1, "papers": {}, "files": {}, "issues": []}

    def include(z, path, name, pid, expected):
        entry = {"id": pid, "expected_sha256": expected, "sha256": None, "bytes": None}
        report["files"][name] = entry
        if not path.is_file():
            report["issues"].append({"id": pid, "path": name, "reason": "缺失"})
            return
        z.write(path, name)
        entry["bytes"] = z.getinfo(name).file_size

    try:
        # Serialise attachment changes only through the snapshot and file copy.
        with lib.session(True) as c, lib.session() as src:
            snap = sqlite3.connect(temp)
            try:
                src.backup(snap)
                if snap.execute("pragma quick_check").fetchall() != [("ok",)]:
                    raise ValueError("数据库快照检查未通过")
            finally:
                snap.close()
            with ZipFile(part, "x", ZIP_DEFLATED) as z:
                include(z, temp, DATABASE, None, checksum(temp))
                for row in c.execute(
                    "SELECT * FROM papers WHERE merged_into IS NULL AND NOT purged ORDER BY id"
                ):
                    pid = f"L{row['id']:06}"
                    cited = json.loads(row["data"])["collection"]["cited"]
                    report["papers"][pid] = {
                        "pdf": _state(row["filename"], row["digest"]),
                        "md": _state(row["md_dir"], row["md_digest"]),
                        "tr_pdf": _state(row["tr_filename"], row["tr_digest"]),
                        "tr_md": _state(row["tr_md_dir"], row["tr_md_digest"]),
                        "cited": cited,
                        "trash": bool(row["trashed_at"]),
                    }
                    if cited and not row["filename"]:
                        report["issues"].append(
                            {"id": pid, "reason": "已引用，待补 PDF"}
                        )
                    for path, expected in attachments(storage_root(lib, row), row):
                        include(
                            z,
                            path,
                            path.relative_to(lib.home).as_posix(),
                            pid,
                            expected,
                        )
        # Verify actual archived bytes, including changes made during the copy.
        with ZipFile(part, "a", ZIP_DEFLATED) as z:
            for name, entry in report["files"].items():
                if entry["bytes"] is None:
                    continue
                actual = _zip_digest(z, name)
                entry["sha256"] = actual
                if actual != entry["expected_sha256"]:
                    if name == DATABASE:
                        raise ValueError("备份中的数据库快照校验失败")
                    report["issues"].append(
                        {"id": entry["id"], "path": name, "reason": "内容已变化"}
                    )
            report["complete"] = not report["issues"]
            z.writestr(MANIFEST, json.dumps(report, ensure_ascii=False, indent=2))
        name = base + (".zip" if report["complete"] else "-INCOMPLETE.zip")
        with ZipFile(part) as z:
            if json.loads(z.read(MANIFEST)) != report:
                raise ValueError("备份清单校验失败")
        part.rename(folder / name)
        if report["issues"]:
            raise IncompleteBackup(name, report["issues"])
        return name
    finally:
        temp.unlink(missing_ok=True)
        part.unlink(missing_ok=True)
