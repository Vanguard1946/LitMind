"""End-to-end v0.2.0 checks. All files are created in the test folder."""

import tempfile
from pathlib import Path
from zipfile import ZipFile

from playwright.sync_api import expect

from backend.library import Library
from backend.models import Metadata
from tests.test_litmind import make_md, make_pdf


def management(page, folder):
    page.set_default_timeout(7500)
    lib = Library(folder)
    make_pdf(lib.inbox / "article.pdf")
    make_md(lib.inbox / "含图论文")
    (lib.inbox / "bad.pdf").write_bytes(b"bad")

    def btn(name):
        return page.get_by_role("button", name=name, exact=True)

    def accept():
        page.once("dialog", lambda d: d.accept())

    def nav(name):
        page.locator(".nav").filter(has_text=name).click()

    modal = page.locator("dialog")
    rows = page.locator(".paper")
    nav("收件箱")
    btn("全选收件箱").click()
    btn("导入所选（3）").click()
    expect(modal.locator(".results")).to_contain_text("成功 2 · 失败 1")
    expect(modal.locator(".fileRow")).to_have_count(1)
    assert lib.inbox_files() == ["bad.pdf"]
    assert (lib.pdfs / "含图论文" / "auto" / "full.md").is_file()
    assert (lib.pdfs / "article.pdf").is_file()
    btn("关闭").click()
    expect(rows).to_have_count(2)
    btn("批量处理").click()
    btn("全选本页").click()
    select = page.get_by_label("批量操作", exact=True)
    select.select_option("keyword")
    page.get_by_label("追加关键词", exact=True).fill("测试组")
    accept()
    btn("执行操作").click()
    expect(page.locator(".results")).to_contain_text("成功 2")
    expect(page.locator(".paper .tag")).to_have_count(2)
    btn("全选本页").click()
    select.select_option("export")
    with page.expect_download() as dl:
        btn("执行操作").click()
    with ZipFile(dl.value.path()) as z:
        assert len(z.namelist()) == 2
    select.select_option("trash")
    page.screenshot(path=".venv/batch.png")
    accept()
    btn("执行操作").click()
    expect(page.locator(".results")).to_contain_text("成功 2")
    expect(rows).to_have_count(0)
    assert not list(lib.pdfs.iterdir())
    assert len(list(lib.trash.iterdir())) == 2
    btn("退出批量").click()
    nav("回收站")
    expect(modal.locator(".fileRow")).to_have_count(2)
    btn("全选结果").click()
    btn("还原所选（2）").click()
    expect(modal.get_by_text("回收站为空")).to_be_visible()
    btn("关闭").click()
    expect(rows).to_have_count(2)
    rows.filter(has_text="含图论文").click()
    assert not list(lib.trash.iterdir())
    expect(modal.locator("footer").get_by_text("移入回收站")).to_be_visible()
    expect(btn("永久删除")).to_have_count(0)
    page.once("dialog", lambda d: d.dismiss())
    btn("移入回收站").click()
    expect(modal).to_be_visible()
    assert (lib.pdfs / "含图论文").exists()
    accept()
    btn("移入回收站").click()
    expect(rows).to_have_count(1)
    nav("回收站")
    expect(modal.locator(".fileRow")).to_have_count(1)
    page.screenshot(path=".venv/trash.png")
    btn("永久删除").click()
    expect(modal).to_contain_text("08_回收站 / ")
    queued = lib.trash / lib.trash_list()[0]["id"]
    assert (queued / "含图论文/auto/full.md").exists()
    expect(btn("确认永久删除")).to_be_disabled()
    modal.get_by_role("textbox").fill(lib.trash_list()[0]["id"])
    btn("确认永久删除").click()
    expect(modal.get_by_text("回收站为空")).to_be_visible()
    assert not queued.exists() and (lib.pdfs / "article.pdf").exists()
    btn("关闭").click()
    assert not (lib.inbox / "含图论文").exists()
    assert not (lib.pdfs / "含图论文").exists()
    # Add translated PDF and translated Markdown to the remaining PDF card.
    rows.first.click()
    btn("原文与译文").click()
    btn("编辑").click()
    translated = make_pdf(folder / "译文.pdf")
    with translated.open("ab") as out:
        out.write(b"\n% translation")
    modal.get_by_label("选择译文 PDF").set_input_files(translated)
    expect(modal.get_by_text("查看译文 · 2 页")).to_be_visible()
    btn("编辑").click()
    md = make_md(folder / "自译版")
    (md / "auto" / "full.md").write_text("中文译文", encoding="utf8")
    with page.expect_file_chooser() as chooser:
        btn("添加译文 MD 文件夹").click()
    chooser.value.set_files(md)
    link = modal.get_by_role("link", name="查看译文 MD")
    expect(link).to_be_visible()
    assert page.request.get(link.evaluate("el => el.href")).text() == "中文译文"
    btn("关闭").click()
    dropdown = page.get_by_label("原文", exact=True)
    expect(dropdown.locator("option").filter(has_text="有译文")).to_have_count(0)
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("有译文")
    nav("备份与恢复")
    expect(modal).to_contain_text("05_备份")
    page.once("dialog", lambda d: d.dismiss())
    btn("备份数据库").click()
    page.keyboard.press("Escape")
    expect(modal).to_have_count(0)
    assert not list((lib.base / "05_备份").glob("*.zip"))
    nav("备份与恢复")
    accept()
    btn("备份数据库").click()
    expect(modal.locator(".feedback")).to_contain_text("备份校验通过")
    btn("完成").click()
    assert len(list((lib.base / "05_备份").glob("*.zip"))) == 1
    archive = next((lib.base / "05_备份").glob("*.zip"))
    lib.ingest(meta=Metadata(title="备份之后新增的文献"))
    page.reload()
    expect(rows).to_have_count(2)
    nav("备份与恢复")
    btn("校验并预览").click()
    expect(modal).to_contain_text("1 篇文献")
    page.screenshot(path=".venv/recovery.png")
    expect(modal).to_contain_text("将移除 · 1")
    accept()
    with page.expect_event("load"):
        btn("恢复数据库").click()
    expect(rows).to_have_count(1)
    nav("备份与恢复")
    modal.locator(".fileRow").filter(has_text="BeforeRestore").get_by_role(
        "button"
    ).click()
    accept()
    with page.expect_event("load"):
        btn("恢复数据库").click()
    expect(rows).to_have_count(2)
    nav("备份与恢复")
    modal.locator("input[type=file]").set_input_files(archive)
    expect(modal).to_contain_text("备份校验通过")
    btn("完成").click()
    for i in range(50):
        Library(folder).ingest(meta=Metadata(title=f"跨页{i}"))
    page.reload()
    expect(rows).to_have_count(50)
    btn("批量处理").click()
    rows.first.click()
    btn("下一页").click()
    expect(rows).to_have_count(2)
    rows.first.click()
    expect(page.locator(".selection")).to_contain_text("已选 2 篇")
    accept()
    btn("执行操作").click()
    expect(page.locator(".results")).to_contain_text("成功 2")
    assert Library(folder).overview()["counts"]["我的收藏"] == 2
    btn("退出批量").click()
    page.set_viewport_size({"width": 390, "height": 844})
    btn("导航").click()
    nav("备份与恢复")
    expect(modal.locator(".activePath")).to_be_visible()
    assert modal.evaluate("el=>el.scrollWidth<=el.clientWidth+1")


if __name__ == "__main__":
    from tests.smoke_web import run

    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp), management)
