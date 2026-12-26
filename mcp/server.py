"""Launch with an absolute interpreter and script path; keep stdout for MCP."""

import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcp.server.fastmcp import FastMCP, Image

from backend.close_reading import CloseReading
from backend.library import Library
from backend.models import (
    AttributedReflection,
    Edit,
    Metadata,
    MetadataPatch,
    ReadingPatch,
)
from backend.originals import figure_bytes
from backend.papers import image_bytes

server = FastMCP("LitMind")
lib = Library()


@server.tool()
def search_papers(query: str = "", offset: int = 0, limit: int = 20) -> dict:
    """检索文献及知识点，空格分隔的词须全部命中。不同同义词请分批查询。"""
    return lib.search(query, min(50, max(1, limit)), max(0, offset))


@server.tool()
def search_knowledge(
    query: str = "", category: str = "", use: str = "", offset: int = 0, limit: int = 30
) -> dict:
    """跨论文查找单条知识点与出处，按类型或用途（如候选引用）筛选。"""
    return lib.knowledge(query, category, use, max(0, offset), min(60, max(1, limit)))


@server.tool()
def pending_papers(queue: str = "pending") -> list[str]:
    """默认 pending 为有原文待读或待复核。missing 待补原文，citation_pdf 已引用待补 PDF，review 原文版本待复核。"""
    return lib.pending(queue)


@server.tool()
def list_inbox() -> list[str]:
    """列出用户收件箱中的 PDF 和 MD 文件夹名称。"""
    return lib.inbox_files()


@server.tool()
def import_batch(filenames: list[str]) -> dict:
    """批量导入指定的收件箱 PDF 或 MD 文件夹。成功校验后移入原文收藏，重复或失败留在收件箱。查看每项 warning。"""
    return lib.take_many(filenames)


@server.tool()
def import_inbox(
    filename: str, attach_to: str | None = None, translation: bool = False
) -> dict:
    """从收件箱移入原文收藏，成功后通过 get_sources 定位。补件传 attach_to。自译版指定已有编号并传 translation=true，勿混放两版。"""
    return lib.take_inbox(filename, target=attach_to, translation=translation)


@server.tool()
def add_paper(metadata: Metadata, confirmed: bool) -> dict:
    """只有用户已明确确认要收录的候选文献，才可设 confirmed 并正式入库。"""
    if not confirmed:
        raise ValueError("请先取得收录确认")
    return lib.ingest(meta=metadata)


@server.tool()
def get_brief(paper_id: str, include_abstract: bool = False) -> dict:
    """只读取精简题录、阅读状态和附件数量，可选原始摘要。写入之前须使用 get_paper 获取最新完整卡片。"""
    return lib.brief(paper_id, include_abstract)


@server.tool()
def get_paper(paper_id: str) -> dict:
    """读取完整文献卡片及 version。"""
    return lib.get(paper_id)


@server.tool()
def get_sources(
    paper_id: str, offset: int = 0, limit: int = 12, translation: bool = False
) -> dict:
    """默认返回原文，translation=true 仅返回自译版。按 next_offset 续取，每页最多 100 张。先读 MD 和本地配图，缺图回查同版 PDF。"""
    return lib.sources(paper_id, offset, limit, translation)


@server.tool()
def read_markdown(
    paper_id: str, offset: int = 0, limit: int = 16000, translation: bool = False
) -> dict:
    """按字符读取 MD，next_offset 为 null 表示已到末尾。读取自译版时各页及配图均传 translation=true。"""
    return lib.read_md(paper_id, offset, limit, translation)


@server.tool()
def view_md_image(paper_id: str, ref: str, translation: bool = False) -> Image:
    """查看 MD 配图，例如 images/fig1.jpg。自译版配图传 translation=true。"""
    return Image(
        data=figure_bytes(lib.figure(paper_id, ref, translation)), format="png"
    )


@server.tool()
def view_pdf_page(paper_id: str, page: int, translation: bool = False) -> Image:
    """渲染指定 PDF 页。translation=true 查看译文，核实题录和证据必须看原文。"""
    return Image(data=image_bytes(lib.pdf(paper_id, translation), page), format="png")


@server.tool()
def save_review(
    paper_id: str,
    version: int,
    reading: ReadingPatch,
    metadata: MetadataPatch | None = None,
    replace_points: bool = False,
    confirm_review: bool = False,
) -> dict:
    """仅更新提交字段。points 须含完整列表，确认修改或移除旧知识点时才设 replace_points=true。仅核对新原文、页码、图号与结论后才可设 confirm_review=true。DOI 冲突请报告目标编号，交由用户在网页确认合并。"""
    return lib.update(
        paper_id,
        Edit(
            version=version,
            reading=reading,
            meta=metadata,
            replace_points=replace_points,
            confirm_review=confirm_review,
        ),
    )


@server.tool()
def save_close_reading(paper_id: str, version: int, changes: CloseReading) -> dict:
    """按 get_paper 的最新版本一次保存协同精读成果。discussion 只追加新结论。仅用户明确要求写综合精读笔记时传 notes 并设 authorized=true。points 按原列表零基下标定向修订或合并，有原文依据才写。省略不变项，不改个人阅读状态。"""
    card = lib.get(paper_id)
    edit = changes.to_edit(card, version)
    saved = lib.update(paper_id, edit)
    return {
        "id": saved["id"],
        "version": saved["version"],
        "changed": saved["version"] != version,
        "point_count": len(saved["reading"]["points"]),
    }


@server.tool()
def save_discussion(paper_id: str, version: int, conclusions: str) -> dict:
    """更新整份讨论结论。先合并已有结论，只保存值得回看的问答，区分用户观点和 AI 推断。"""
    return lib.update(paper_id, Edit(version=version, discussion=conclusions))


@server.tool()
def list_reflections(paper_id: str | None = None) -> list[dict]:
    """查询问题与灵感，支持按文献筛选。"""
    return [r for r in lib.reflections() if not paper_id or paper_id in r["papers"]]


@server.tool()
def save_reflection(
    item: AttributedReflection, rid: int | None = None, version: int | None = None
) -> dict:
    """新增或更新跨文献问题与灵感。origin 必填，按实际提出者填写。修改时提供原 id、version 与完整记录。"""
    return lib.reflect(item, rid, version)


if __name__ == "__main__":
    if getattr(sys, "frozen", False):
        # The SDK wraps and closes the output buffer. Give it a duplicate so
        # the Windows bootloader can still flush both stdout handles on exit.
        import os

        original = sys.stdout
        try:
            sys.stdout = os.fdopen(os.dup(original.fileno()), "w", encoding="utf-8")
            server.run(transport="stdio")
        finally:
            sys.stdout = original
    else:
        server.run(transport="stdio")
