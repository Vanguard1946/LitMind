"""Immutable record snapshots. Attachments are descriptors, never binary backups."""

import hashlib
import json

from .errors import Conflict
from .models import Card, Reflection


def upgrade(c):
    if not c.in_transaction:
        c.execute("BEGIN IMMEDIATE")
    columns = {r["name"] for r in c.execute("pragma table_info(history)")}
    if "action" not in columns:
        c.execute(
            "alter table history add column action text not null default '旧版记录'"
        )
        c.execute("alter table history add column attachments text")
    c.execute("""create table if not exists reflection_history(
        rid integer references reflections(id),version integer,data text,changed text,
        action text,primary key(rid,version))""")
    c.execute("pragma user_version=4")


def manifest_id(row):
    if not row["md_manifest"]:
        return None
    stable = json.dumps(json.loads(row["md_manifest"]), sort_keys=True)
    return hashlib.sha256(stable.encode()).hexdigest()


def snapshot(c, row, stamp, action):
    files = {
        "pdf": bool(row["filename"]),
        "md": bool(row["md_dir"]),
        "tr_pdf": bool(row["tr_filename"]),
        "tr_md": bool(row["tr_md_dir"]),
        "pdf_digest": row["digest"],
        "md_digest": row["md_digest"],
        "manifest_id": manifest_id(row),
        "review_required": bool(row["review_required"]),
    }
    c.execute(
        "insert into history(paper,version,data,changed,action,attachments) values(?,?,?,?,?,?)",
        (row["id"], row["version"], row["data"], stamp, action, json.dumps(files)),
    )


def remember_reflection(c, rid, stamp, action):
    c.execute(
        """insert into reflection_history(rid,version,data,changed,action)
        select id,version,data,?,? from reflections where id=?""",
        (stamp, action, rid),
    )


def versions(c, key, *, reflection=False):
    if reflection:
        rows = c.execute(
            "select *, null as attachments from reflection_history where rid=? order by version desc",
            (key,),
        )
    else:
        rows = c.execute(
            "select * from history where paper=? order by version desc", (key,)
        )
    return [
        {
            "version": r["version"],
            "changed": r["changed"],
            "action": r["action"],
            "data": json.loads(r["data"]),
            "attachments": json.loads(r["attachments"]) if r["attachments"] else None,
        }
        for r in rows
    ]


def restore_card(c, row, request, stamp):
    if row["version"] != request.version:
        raise Conflict("卡片已更新，请重新打开历史")
    record = c.execute(
        "select * from history where paper=? and version=?",
        (row["id"], request.snapshot),
    ).fetchone()
    if not record:
        raise ValueError("找不到该文献的历史版本")
    old = Card.model_validate_json(record["data"])
    current = Card.model_validate_json(row["data"])
    old.collection.cited = current.collection.cited
    if current.collection.cited:
        old.meta.doi = current.meta.doi
    if (
        old.meta.doi
        and c.execute(
            "select 1 from papers where doi=? and id!=?", (old.meta.doi, row["id"])
        ).fetchone()
    ):
        raise Conflict("旧版 DOI 已被其他文献使用，无法恢复")
    files = json.loads(record["attachments"]) if record["attachments"] else {}
    different = any(
        files.get(key) and files[key] != row[field]
        for key, field in (("pdf_digest", "digest"), ("md_digest", "md_digest"))
    )
    if files.get("manifest_id") and files["manifest_id"] != manifest_id(row):
        different = True
    review = bool(row["review_required"] or files.get("review_required") or different)
    snapshot(c, row, stamp, "恢复版本")
    c.execute(
        """update papers set data=?,doi=?,version=version+1,updated=?,review_required=? where id=?""",
        (old.dump(), old.meta.doi or None, stamp, review, row["id"]),
    )


def restore_reflection(lib, c, rid, request, stamp):
    current = c.execute("select version from reflections where id=?", (rid,)).fetchone()
    if not current or current["version"] != request.version:
        raise Conflict("随记已更新，请重新打开历史")
    record = c.execute(
        "select data from reflection_history where rid=? and version=?",
        (rid, request.snapshot),
    ).fetchone()
    if not record:
        raise ValueError("找不到该随记的历史版本")
    old = Reflection.model_validate_json(record["data"])
    old.papers = list(
        dict.fromkeys(f"L{lib.row(c, pid, follow=True)['id']:06}" for pid in old.papers)
    )
    remember_reflection(c, rid, stamp, "恢复版本")
    c.execute(
        "update reflections set data=?,version=version+1 where id=?", (old.dump(), rid)
    )
    return dict(old.model_dump(), id=rid, version=request.version + 1)
