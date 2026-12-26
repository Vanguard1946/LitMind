"""Exercise the v0.3.0 safeguards in temporary libraries. Run python -m scripts.audit_v030."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from backend import recovery
from backend.library import Conflict, Library
from backend.models import Edit, Metadata, Reflection
from tests.test_litmind import make_pdf


def report(case, **observations):
    print(case, json.dumps(observations, ensure_ascii=False))


def add(lib, title):
    return lib.ingest(meta=Metadata(title=title))["paper"]["id"]


def note(lib, pid, text):
    return lib.reflect(
        Reflection(category="科学问题", status="未解决", papers=[pid], text=text)
    )["id"]


def roots(tmp):
    a, b = tmp / "A", tmp / "B"
    try:
        Library(a)
    except ValueError:
        pass
    assert not a.exists()
    first = Library.create(a)
    second = recovery.choose(
        first, recovery.Choose(home=str(b), create=True, confirmed=True), persist=False
    )
    try:
        add(first, "旧会话写入")
        raise AssertionError("Stale write")
    except Conflict:
        report(
            "roots",
            implicit_creation=False,
            previous_client_can_write=False,
            selected=second.base.name,
        )


def snapshot(tmp):
    lib = Library.create(tmp / "timeline")
    pid = lib.ingest(path=make_pdf(lib.inbox / "sample.pdf"))["paper"]["id"]
    path = lib.base / "05_备份" / lib.backup()
    lib.update(pid, Edit(version=1, discussion="快照之后"))
    paper = add(lib, "快照之后的文献")
    reflection = note(lib, pid, "快照之后的问题")
    view = recovery.preview(lib, path)
    recovery.restore(
        lib, recovery.Recover(file=path.name, digest=view["digest"], confirmed=True)
    )
    try:
        lib.update(pid, Edit(version=1, discussion="旧草稿"))
        raise AssertionError("Old draft accepted")
    except Conflict:
        lib = Library(lib.base)
    report(
        "rewind",
        paper_ids=[paper, add(lib, "另一篇文献")],
        reflection_ids=[reflection, note(lib, pid, "另一个问题")],
        old_draft_accepted=False,
    )
    pdf = lib.pdf(pid)
    pdf.write_bytes(pdf.read_bytes() + b"\n% synthetic change")
    try:
        lib.sources(pid)
        raise AssertionError("Wrong PDF exposed")
    except Conflict:
        report(
            "same-name",
            restore_blocked=recovery.preview(lib, path)["blocked"],
            database_backup_ok=bool(lib.backup()),
        )


def legacy_trash(tmp):
    lib = Library.create(tmp / "legacy")
    pid = lib.ingest(path=make_pdf(lib.inbox / "old.pdf"))["paper"]["id"]
    pdf = lib.pdf(pid)
    with lib.session(True) as db:
        db.execute("update papers set trashed_at='old', in_bin=0")
    Library(lib.base, migrate_trash=False)
    stayed = pdf.is_file()
    reopened = Library(lib.base)
    report(
        "restart",
        stayed_on_first_open=stayed,
        moved_on_next_open=not pdf.exists()
        and (reopened.trash / pid / pdf.name).is_file(),
    )


if __name__ == "__main__":
    with TemporaryDirectory(prefix="litmind-review-") as folder:
        root = Path(folder).resolve()
        roots(root)
        snapshot(root)
        legacy_trash(root)
