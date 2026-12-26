"""Run after frontend build using a temporary library and an isolated Edge session."""

import socket
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

from backend.web import build_app
from tests.test_litmind import make_md, make_pdf
from tests.web_p2 import check_p2
from tests.web_workflow import check_workflow


def original_scenario(page, folder):
    expect(page.locator("h2")).to_have_text("从第一篇论文开始")
    page.screenshot(path=".venv/home.png")
    page.locator("input[type=file]").first.set_input_files(make_pdf(folder / "doc.pdf"))
    expect(page.locator("dialog h2")).to_have_text("Urban climate (demo)")
    card = page.locator("dialog")
    edit = card.get_by_role("button", name="编辑", exact=True)
    controls = card.locator("input, textarea, select")
    expect(page.locator(".nav").filter(has_text="正式引用")).to_have_count(0)
    for tab in ("粗读与知识点", "精读与讨论", "原文与译文", "题录信息"):
        card.get_by_text(tab, exact=True).click()
        expect(controls).to_have_count(0)
        expect(card.get_by_text("保存修改")).to_have_count(0)
    expect(card.get_by_text("查看原文", exact=False)).to_be_visible()

    def intercept_reveal(route):
        assert route.request.method == "POST"
        route.fulfill(json={"opened": True, "path": "demo.pdf"})

    page.route("**/api/papers/*/reveal?*", intercept_reveal)
    with page.expect_response(lambda r: "/reveal?" in r.url) as opening:
        card.get_by_role("button", name="打开文件位置").click()
    assert opening.value.url.endswith("/L000001/reveal?translation=false&md=false")
    authors = (
        "Author A, Author B, Author C, Author D, Author E, Author F, Author G, Author H"
    )
    edit.click()
    page.get_by_label("作者", exact=True).fill(authors)
    page.get_by_label("关键词").fill("环境监测，测试")
    page.get_by_text("保存修改").click()
    expect(page.get_by_text("已保存", exact=True)).to_be_visible()
    expect(controls).to_have_count(0)
    expect(card.get_by_text(authors)).to_be_visible()
    page.screenshot(path=".venv/card.png")
    edit.click()
    page.get_by_label("关键词").fill("不应保存")
    card.get_by_text("原文与译文").click()
    expect(card.get_by_label("已正式引用", exact=False)).to_have_count(0)
    card.get_by_label("加入我的收藏").check()
    page.once("dialog", lambda d: d.accept())
    card.get_by_text("取消", exact=True).click()
    expect(card.get_by_text("未收藏")).to_be_visible()
    card.get_by_text("题录信息").click()
    expect(card.get_by_text("环境监测", exact=True)).to_be_visible()
    expect(card.get_by_text("不应保存")).to_have_count(0)
    page.get_by_text("粗读与知识点").click()
    edit.click()
    page.get_by_text("增加知识点").click()
    page.get_by_label("内容", exact=False).fill("树荫观测模拟数据")
    page.get_by_text("候选引用").click()
    page.get_by_text("保存修改").click()
    expect(page.get_by_text("已保存", exact=True)).to_be_visible()
    expect(controls).to_have_count(0)
    expect(card.get_by_text("树荫观测模拟数据")).to_be_visible()
    card.get_by_text("精读与讨论").click()
    edit.click()
    card.get_by_label("综合精读笔记").fill("仅用于测试的笔记")
    card.get_by_text("保存修改").click()
    expect(card.get_by_text("仅用于测试的笔记")).to_be_visible()
    expect(controls).to_have_count(0)
    md = make_md(folder / "MinerU")
    edit.click()
    card.locator("input[webkitdirectory]").set_input_files(md)
    expect(card.get_by_text("查看 MD", exact=True)).to_be_visible()
    expect(card.get_by_text("查看原文", exact=False)).to_be_visible()
    expect(controls).to_have_count(0)
    card.get_by_text("粗读与知识点").click()
    edit.click()
    card.get_by_label("内容", exact=False).fill("树荫观测模拟数据（复核）")
    card.get_by_text("保存修改").click()
    expect(controls).to_have_count(0)
    expect(card.get_by_text("树荫观测模拟数据（复核）")).to_be_visible()
    page.get_by_label("关闭").click()
    page.locator("button.nav").filter(has_text="知识点").click()
    expect(page.get_by_text("树荫观测模拟数据")).to_be_visible()
    page.locator("button.nav").filter(has_text="全部文献").click()
    page.get_by_placeholder("搜索标题、作者、关键词或知识点").fill("环境监测")
    expect(page.locator(".paper")).to_have_count(1)
    page.get_by_text("添加文献").click()
    page.get_by_text("录入题录").click()
    page.get_by_label("原文标题").fill("街区观测记录")
    page.get_by_text("保存题录").click()
    expect(page.locator("dialog h2")).to_have_text("街区观测记录")
    expect(controls).to_have_count(0)
    edit.click()
    expect(card.get_by_text("补充 PDF")).to_be_visible()
    card.get_by_text("取消", exact=True).click()
    expect(controls).to_have_count(0)
    page.get_by_label("关闭").click()
    page.get_by_text("清除", exact=True).click()
    expect(page.locator(".paper")).to_have_count(2)
    page.screenshot(path=".venv/list.png")
    page.get_by_text("添加文献").click()
    card.locator("input[webkitdirectory]").set_input_files(md)
    expect(card.get_by_text("查看 MD", exact=True)).to_be_visible()
    page.get_by_label("关闭").click()
    expect(page.locator(".paper")).to_have_count(2)
    page.get_by_text("备份与恢复", exact=True).click()
    page.once("dialog", lambda d: d.accept())
    page.get_by_role("button", name="备份数据库").click()
    expect(page.locator("dialog .feedback")).to_contain_text("备份校验通过")
    next((folder / "02_原文收藏").rglob("*.jpg")).unlink()
    page.get_by_role("button", name="核对附件").click()
    expect(page.locator("dialog")).to_contain_text("L000001")
    expect(page.locator("dialog")).to_contain_text("缺失")
    page.get_by_role("button", name="完成", exact=True).click()
    check_workflow(page, folder)
    check_p2(page, folder)
    page.set_viewport_size({"width": 390, "height": 820})
    page.screenshot(path=".venv/mobile.png")
    assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")


def setup_scenario(page, folder):
    expect(page.get_by_text("打开或创建文献库")).to_be_visible()
    assert not folder.exists()

    def choose(target, action):
        page.get_by_label("文献库根目录").fill(str(target))
        page.once("dialog", lambda d: d.accept())
        with page.expect_event("load"):
            page.get_by_role("button", name=action, exact=True).click()
        expect(page.get_by_text("从第一篇论文开始")).to_be_visible()

    choose(folder, "创建新库")
    page.get_by_role("button", name="文献库管理").click()
    other = folder.parent / "备用库"
    from backend.library import Library

    Library.create(other)
    choose(other, "打开已有库")
    page.get_by_role("button", name="文献库管理").click()
    expect(page.locator(".activePath")).to_contain_text(str(other))


def run(folder, scenario=None):
    from backend.library import Library

    if scenario != setup_scenario:
        Library.create(folder)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(
            build_app(folder), host="127.0.0.1", port=port, log_level="error"
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 820})
        page.set_default_timeout(4500)
        errors = []
        page.on("pageerror", errors.append)
        page.goto("http://127.0.0.1:" + str(port))
        (scenario or original_scenario)(page, folder)
        assert not errors, errors
        browser.close()
    server.should_exit = True
    thread.join(timeout=3)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
    from tests.web_management import management

    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp), management)

    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp) / "测试 文献库", setup_scenario)
