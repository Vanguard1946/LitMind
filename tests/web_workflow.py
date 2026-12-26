"""End-to-end interactions for the seven P1 items. Called from smoke_web."""

from playwright.sync_api import expect

from backend.library import Library
from backend.models import Collection, Edit, Metadata
from tests.test_litmind import fixture_reading, make_md, make_pdf


def check_workflow(page, folder):
    lib = Library(folder)
    dialog = page.locator("dialog")
    close = dialog.get_by_role("button", name="关闭", exact=True)

    def nav(name):
        page.locator("button.nav").filter(has_text=name).click()

    rows = page.locator(".paper")

    def guarded(control, value):
        control.fill(value)
        prompts = []

        def reject(d):
            prompts.append(d.message)
            d.dismiss()

        for action in [
            lambda: page.keyboard.press("Escape"),
            close.click,
            dialog.get_by_text("取消", exact=True).click,
        ]:
            page.once("dialog", reject)
            action()
            expect(control).to_have_value(value)
        assert len(prompts) == 3
        page.once("dialog", lambda d: d.accept())
        close.click()
        expect(dialog).to_have_count(0)

    page.get_by_text("添加文献", exact=True).click()
    dialog.get_by_text("录入题录").click()
    guarded(dialog.get_by_label("原文标题"), "未保存题名")
    nav("科学问题")
    page.get_by_text("新增记录").click()
    guarded(dialog.get_by_label("内容"), "保留问题")
    nav("科研灵感")
    page.get_by_text("新增记录").click()
    guarded(dialog.get_by_label("内容"), "保留灵感")
    nav("待补原文")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("街区观测记录")
    nav("待 AI 粗读")
    expect(rows).to_have_count(1)
    rows.first.click()
    expect(dialog.get_by_text("库内配图缺失", exact=False)).to_be_visible()
    close.click()
    md = make_md(lib.inbox / "仅MD")
    (md / "auto" / "full.md").write_text("![不存在](images/lost.png)", encoding="utf8")
    pid = lib.ingest(path=md)["paper"]["id"]
    lib.update(pid, Edit(version=1, collection=Collection(cited=True)))
    page.reload()
    nav("我的收藏")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text(pid)
    expect(rows).to_contain_text("旧版保护记录待补 PDF")
    rows.first.click()
    expect(dialog.get_by_text("未登记的图片链接", exact=False)).to_be_visible()
    expect(dialog.get_by_role("button", name="移入回收站")).to_be_disabled()
    dialog.get_by_text("编辑", exact=True).click()
    pdf = make_pdf(folder / "补充.pdf")
    with pdf.open("ab") as f:
        f.write(b"\n% citation")
    dialog.locator("input[accept='application/pdf']").set_input_files(pdf)
    expect(dialog.get_by_text("已保存", exact=True)).to_be_visible()
    close.click()
    expect(rows).to_have_count(1)
    expect(rows).not_to_contain_text("旧版保护记录待补 PDF")
    assert lib.get(pid)["collection"]["cited"]
    target = lib.ingest(meta=Metadata(title="主卡试验", doi="10.1234/field"))["paper"][
        "id"
    ]
    other = make_pdf(folder / "另一篇.pdf")
    with other.open("ab") as f:
        f.write(b"\n% another")
    src = lib.ingest(path=other)["paper"]["id"]
    lib.update(src, Edit(version=1, reading=fixture_reading()))
    lib.release(src, 2)
    with other.open("ab") as f:
        f.write(b"\n% v2")
    lib.ingest(path=other, target=src)
    page.reload()
    nav("知识点")
    page.locator("header input").fill(src + " PDF 1")
    expect(page.locator("section.note")).to_have_count(1)
    page.locator("section.note button.link").click()
    expect(dialog.locator(".hit")).to_contain_text("PDF 1")
    expect(dialog.get_by_text("原文版本待复核", exact=True)).to_be_visible()
    page.once("dialog", lambda d: d.accept())
    dialog.get_by_text("已完成复核", exact=True).click()
    expect(dialog.get_by_text("已保存", exact=True)).to_be_visible()
    assert not lib.get(src)["review_required"]
    close.click()
    nav("全部文献")
    page.locator("header input").fill(src + " PDF 1")
    expect(rows).to_have_count(1)
    rows.first.click()
    expect(dialog.locator(".hit")).to_contain_text("PDF 1")
    dialog.get_by_text("题录信息", exact=True).click()
    dialog.get_by_text("编辑", exact=True).click()
    guarded(dialog.get_by_label("作者", exact=True), "测试草稿")
    rows.first.click()
    dialog.get_by_text("题录信息", exact=True).click()
    dialog.get_by_text("编辑", exact=True).click()
    dialog.get_by_label("DOI", exact=True).fill("10.1234/field")
    dialog.get_by_text("保存修改", exact=True).click()
    expect(dialog.get_by_text("相同 DOI · 合并预览")).to_be_visible()
    expect(dialog.get_by_text("主卡试验", exact=True)).to_be_visible()
    dialog.get_by_text("返回编辑").click()
    expect(dialog.get_by_label("DOI", exact=True)).to_have_value("10.1234/field")
    dialog.get_by_text("保存修改", exact=True).click()
    dialog.get_by_text("确认合并").click()
    expect(dialog.locator("h2")).to_have_text("主卡试验")
    assert lib.get(src)["id"] == target and lib.get(target)["has_pdf"]
    close.click()
    nav("全部文献")
    expect(rows).to_have_count(4)
