"""Browser checks for independent requests, short screens, sharing and history."""

from playwright.sync_api import expect

from backend.library import Library
from backend.models import Edit, Metadata, Personal, Reflection
from tests.test_litmind import make_pdf


def check_p2(page, folder):
    lib = Library(folder)
    for i in range(52):
        lib.ingest(meta=Metadata(title=f"分页论文{i}"))
    title = (
        "多源城市观测数据的时间分辨率及其在街区热环境研究中的应用 " * 12 + "标题末尾"
    )
    pdf = make_pdf(folder / "长标题.pdf")
    with pdf.open("ab") as f:
        f.write(b"\n% long title")
    pid = lib.ingest(path=pdf, meta=Metadata(title=title))["paper"]["id"]
    lib.update(
        pid, Edit(version=1, personal=Personal(notes="敏感笔记"), discussion="研究讨论")
    )
    ref = Reflection(
        category="科学问题", status="未解决", text="最初问题", papers=[pid]
    )
    rid = lib.reflect(ref)["id"]
    lib.reflect(ref.model_copy(update={"text": "现有问题"}), rid, 1)
    requests = []
    page.on("request", lambda r: requests.append(r.url))
    page.reload()
    rows = page.locator(".paper")
    expect(rows).to_have_count(50)
    page.get_by_text("下一页", exact=True).click()
    expect(rows).to_have_count(7)
    page.get_by_text("上一页", exact=True).click()
    expect(rows).to_have_count(50)
    rows.filter(has_text=pid).click()
    d = page.locator("dialog")

    def button(text):
        return d.get_by_role("button", name=text, exact=True)

    for w, h in [(390, 844), (844, 390), (320, 640)]:
        page.set_viewport_size({"width": w, "height": h})
        button("展开标题").click()
        assert d.locator("h2").evaluate("el=>el.scrollHeight<=el.clientHeight+1")
        assert d.locator(".cardTabs").evaluate("el=>el.scrollWidth<=el.clientWidth+1")
        assert d.locator(".cardScroll").evaluate("el=>el.clientHeight>165")
        d.locator(".cardScroll").evaluate("el=>el.scrollTop=el.scrollHeight")
        for control in [button("编辑"), button("移入回收站"), button("关闭")]:
            expect(control).to_be_in_viewport()
        button("收起标题").click()
        assert d.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
        page.screenshot(path=f".venv/p2-{w}.png")
    page.set_viewport_size({"width": 1280, "height": 820})
    button("原文与译文").click()
    button("编辑").click()
    expect(button("轻量归档")).to_be_disabled()
    expect(d.get_by_text("请先完成全文粗读", exact=True)).to_be_visible()
    button("取消").click()
    button("导出已保存版").click()
    for private in [False, True]:
        if private:
            d.get_by_label("包含私人内容").check()
        with page.expect_download() as dl:
            d.get_by_text("下载 Markdown").click()
        text = dl.value.path().read_text(encoding="utf8")
        for needle in ("敏感笔记", "研究讨论", "现有问题"):
            assert (needle in text) == private
    button("返回").click()
    button("版本历史").click()
    expect(d.get_by_text("敏感笔记", exact=True)).to_be_visible()
    page.once("dialog", lambda q: q.dismiss())
    button("恢复此版本").click()
    assert lib.get(pid)["version"] == 2
    page.once("dialog", lambda q: q.accept())
    button("恢复此版本").click()
    expect(d.get_by_text("已保存", exact=True)).to_be_visible()
    assert lib.get(pid)["version"] == 3 and lib.get(pid)["has_pdf"]
    button("关闭").click()
    page.locator("button.nav").filter(has_text="科学问题").click()
    expect(page.locator("section.note")).to_have_count(1)
    requests.clear()
    page.locator("header input").fill("现有")
    expect(page.locator(".count")).to_have_text("1 条")
    page.locator("section.note").get_by_text("编辑").click()
    button("版本历史").click()
    expect(d.get_by_text("最初问题", exact=True)).to_be_visible()
    page.once("dialog", lambda q: q.accept())
    button("恢复此版本").click()
    expect(d).to_have_count(0)
    page.locator("header input").fill("最初")
    expect(page.locator("section.note")).to_contain_text("最初问题")
    page.locator("button.nav").filter(has_text="知识点").click()
    page.locator("header input").fill("树荫")
    expect(page.locator("section.note")).to_have_count(1)
    assert not any("/api/papers?" in x for x in requests)
    page.locator("button.nav").filter(has_text="全部文献").click()
    expect(rows).to_have_count(50)
