import argparse
import json
import sys
from pathlib import Path

from backend import recovery
from backend.export import markdown
from backend.integrity import verify_backup
from backend.library import Library
from backend.models import Edit


def main():
    parser = argparse.ArgumentParser(prog="python -m cli")
    parser.add_argument(
        "operation",
        choices=[
            "search",
            "knowledge",
            "get",
            "inbox",
            "import",
            "sources",
            "update",
            "export",
            "backup",
            "verify-backup",
            "init",
            "check-attachments",
            "preview-backup",
            "reflections",
        ],
    )
    parser.add_argument("value", nargs="?", default="")
    parser.add_argument("--attach-to")
    parser.add_argument(
        "--private",
        action="store_true",
        help="导出时包含个人阅读状态、笔记、讨论和关联随记",
    )
    parser.add_argument("--input", type=Path)
    args = parser.parse_args()
    op, v = args.operation, args.value
    if op == "verify-backup":
        if not v:
            parser.error("verify-backup requires a ZIP file or an extracted directory")
        report = verify_backup(Path(v))
        print(
            json.dumps(
                {
                    "complete": True,
                    "files": len(report["files"]),
                    "scope": report.get("scope", "full"),
                    "papers": report["papers"]
                    if report["format"] == 2
                    else len(report["papers"]),
                }
            )
        )
        return
    if op == "init":
        if not v:
            parser.error("init requires an empty absolute directory")
        print(json.dumps({"created": str(Library.create(v).base)}, ensure_ascii=False))
        return
    lib = Library()
    if op == "check-attachments":
        result = recovery.check_attachments(lib)
    elif op == "preview-backup":
        result = recovery.preview(lib, recovery.backup_path(lib, v))
    elif op == "search":
        result = lib.search(v, limit=10000)
    elif op == "knowledge":
        result = lib.knowledge(v, limit=10000)
    elif op == "get":
        result = lib.get(v)
    elif op == "inbox":
        result = lib.inbox_files()
    elif op == "import":
        path = Path(v)
        if path.absolute().parent == lib.inbox:
            result = lib.take_inbox(path.name, target=args.attach_to)
        else:
            result = lib.ingest(path=path, title=path.stem, target=args.attach_to)
    elif op == "sources":
        result = lib.sources(v)
    elif op == "update":
        if not args.input:
            parser.error("update requires --input FILE.json")
        result = lib.update(
            v, Edit.model_validate_json(args.input.read_text(encoding="utf-8-sig"))
        )
    elif op == "export":
        print(
            markdown(
                lib.get(v),
                lib.reflections() if args.private else [],
                private=args.private,
            )
        )
        return
    elif op == "backup":
        result = {"file": lib.backup(), "scope": "database", "attachments": False}
    elif op == "reflections":
        result = lib.reflections()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except (ValueError, OSError) as error:
        sys.exit(str(error))
