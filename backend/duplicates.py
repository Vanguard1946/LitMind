"""Merge a user-confirmed DOI collision inside the existing writer transaction."""

import json

from .history import remember_reflection, snapshot
from .models import Card


def combine(primary, additional, source_id):
    """Keep the DOI card's populated metadata. Never drop notes or evidence."""

    def join(a, b):
        if not a or not b or a == b:
            return a or b
        return f"{a}\n\n【来自 {source_id}】\n{b}"

    def higher(a, b, order):
        return max((a, b), key=order.index)

    out = primary.model_copy(deep=True)
    fields = out.meta.model_dump()
    for name, value in additional.meta.model_dump().items():
        if not fields[name]:
            setattr(out.meta, name, value)
    out.meta.keywords = list(
        dict.fromkeys(primary.meta.keywords + additional.meta.keywords)
    )
    if len(out.meta.keywords) > 60:
        raise ValueError("合并后关键词超过 60 个，请先整理关键词")
    out.collection.cited |= additional.collection.cited
    out.collection.favorite |= additional.collection.favorite
    out.personal.notes = join(primary.personal.notes, additional.personal.notes)
    out.personal.status = higher(
        primary.personal.status,
        additional.personal.status,
        ["未读", "阅读中", "已精读"],
    )
    out.discussion = join(primary.discussion, additional.discussion)
    a, b = out.reading, additional.reading
    a.status = higher(
        a.status, b.status, ["未读全文", "部分阅读", "已全文粗读", "已深度研读"]
    )
    a.scope = join(a.scope, b.scope)
    a.grade = a.grade or b.grade
    a.reason = join(a.reason, b.reason)
    for p in b.points:
        if p not in a.points:
            a.points.append(p)
    return Card.model_validate(out.model_dump())


def merge_locked(c, source, target, draft, stamp):
    sid, tid = source["id"], target["id"]
    old, new = f"L{sid:06}", f"L{tid:06}"
    if sid == tid or not target["doi"] or draft.meta.doi != target["doi"]:
        raise ValueError("合并目标与待核对的 DOI 不一致")
    if source["doi"] and source["doi"] != target["doi"]:
        raise ValueError("原记录已有其他 DOI，请先核实并单独更正")
    for field, label in [
        ("digest", "PDF"),
        ("md_digest", "MD"),
        ("tr_digest", "译文 PDF"),
        ("tr_md_digest", "译文 MD"),
    ]:
        if source[field] and target[field]:
            raise ValueError(f"两张卡都登记过 {label}，请核对版本。两份原文均已保留")
    combined = combine(Card.model_validate_json(target["data"]), draft, old)
    if combined.collection.cited and (
        source["review_required"] or target["review_required"]
    ):
        raise ValueError("请先完成原文版本复核，再合并已引用的卡片")
    for r in (source, target):
        snapshot(c, r, stamp, "合并卡片")
    # Keep the old ID and its history. Move only ownership, never move/delete files.
    c.execute(
        """update papers set merged_into=?,doi=null,filename=null,digest=null,pages=null,
              md_dir=null,md_digest=null,md_manifest=null,
              tr_filename=null,tr_digest=null,tr_pages=null,tr_md_dir=null,tr_md_digest=null,
              tr_md_manifest=null,version=version+1,updated=? where id=?""",
        (tid, stamp, sid),
    )
    c.execute("update papers set merged_into=? where merged_into=?", (tid, sid))
    c.execute(
        """update papers set data=?,filename=coalesce(filename,?),digest=coalesce(digest,?),
             pages=coalesce(pages,?),md_dir=coalesce(md_dir,?),md_digest=coalesce(md_digest,?),
             md_manifest=coalesce(md_manifest,?),review_required=review_required OR ?,
             tr_filename=coalesce(tr_filename,?),tr_digest=coalesce(tr_digest,?),
             tr_pages=coalesce(tr_pages,?),tr_md_dir=coalesce(tr_md_dir,?),
             tr_md_digest=coalesce(tr_md_digest,?),tr_md_manifest=coalesce(tr_md_manifest,?),
             version=version+1,updated=? where id=?""",
        (
            combined.dump(),
            source["filename"],
            source["digest"],
            source["pages"],
            source["md_dir"],
            source["md_digest"],
            source["md_manifest"],
            source["review_required"],
            source["tr_filename"],
            source["tr_digest"],
            source["tr_pages"],
            source["tr_md_dir"],
            source["tr_md_digest"],
            source["tr_md_manifest"],
            stamp,
            tid,
        ),
    )
    for row in c.execute("select id,data from reflections").fetchall():
        item = json.loads(row["data"])
        if old in item["papers"]:
            remember_reflection(c, row["id"], stamp, "合并卡片")
            item["papers"] = list(
                dict.fromkeys(new if p == old else p for p in item["papers"])
            )
            c.execute(
                "update reflections set data=?,version=version+1 where id=?",
                (
                    json.dumps(item, ensure_ascii=False, separators=(",", ":")),
                    row["id"],
                ),
            )
