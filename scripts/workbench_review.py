"""Browser acceptance against a local app; no paid API requests or deployment."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out" / "workbench-review"
OUT.mkdir(parents=True, exist_ok=True)
URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8502"
image = Image.new("RGB", (640, 400), "white")
draw = ImageDraw.Draw(image)
draw.rectangle((60, 60, 580, 340), outline="black", width=4)
for x, y in [(90, 90), (550, 90), (90, 310), (550, 310)]:
    draw.ellipse((x-12, y-12, x+12, y+12), outline="black", width=3)
draw.text((80, 15), "REFERENCE ONLY - dimensions supplied in conversation", fill="black")
image.save(OUT / "reference.png")


def settle(page):
    # Allow the widget websocket event to start its rerun before checking the old idle DOM.
    page.wait_for_timeout(180)
    page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
    expect(page.locator('[data-stale="true"]')).to_have_count(0)


def snap(page, name):
    settle(page)
    page.locator("#workspace").evaluate("e => e.scrollIntoView({behavior:'instant',block:'start'})")
    page.screenshot(path=str(OUT / name))


def send(page, text):
    page.get_by_role("textbox", name="说说你的需求或补充", exact=True).fill(text)
    page.get_by_role("button", name="发送到工作台", exact=True).click()
    expect(page.get_by_role("textbox", name="说说你的需求或补充", exact=True)).to_have_value("")
    settle(page)


def acknowledge(page, image=False):
    if image:
        page.get_by_text("我确认文字参数已完整描述本版形状，图片仅供参考", exact=True).click()
        settle(page)
        expect(page.get_by_role("checkbox", name="我确认文字参数已完整描述本版形状，图片仅供参考", exact=True)).to_be_checked()
    page.get_by_text("我已逐项核对参数、孔布局与原文依据，按本版需求生成并独立回读", exact=True).click()
    settle(page)
    expect(page.get_by_role("checkbox", name="我已逐项核对参数、孔布局与原文依据，按本版需求生成并独立回读", exact=True)).to_be_checked()
    try:
        expect(page.get_by_role("button", name="确认本版需求并生成", exact=True)).to_be_enabled()
    except AssertionError:
        (OUT / "confirmation-debug.txt").write_text(page.locator("body").inner_text(), encoding="utf-8")
        page.screenshot(path=str(OUT / "confirmation-debug.png"))
        raise
    page.get_by_role("button", name="确认本版需求并生成", exact=True).click()


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1500, "height": 1200}, reduced_motion="reduce")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(URL, wait_until="networkidle")
    tab = page.locator('[role="tabpanel"]:visible')
    page.get_by_role("tab", name="生成并验收", exact=True).click()
    tab.get_by_role("button", name="生成并验收", exact=True).click()
    expect(tab.get_by_text("本次检查全部通过", exact=False)).to_be_visible(timeout=45000)
    snap(page, "01-generate.png")
    with page.expect_download() as download:
        tab.get_by_role("button", name="下载 DXF", exact=True).click()
    download.value.save_as(OUT / "generated.dxf")

    page.get_by_role("tab", name="上传 DXF 验收", exact=True).click()
    tab.locator('input[type="file"]').set_input_files(OUT / "generated.dxf")
    expect(tab.get_by_text("文件检查完成，尺寸未验收。", exact=False)).to_be_visible(timeout=30000)
    snap(page, "02-upload.png")

    page.get_by_role("tab", name="需求与参数表", exact=True).click()
    snap(page, "03-workbench-start.png")
    file_input = tab.locator('input[type="file"]')
    file_input.set_input_files({"name": "broken.png", "mimeType": "image/png", "buffer": b"not an image"})
    page.wait_for_timeout(400)  # uploader's HTTP completion precedes its websocket rerun
    settle(page)
    page.get_by_role("button", name="使用这张草图", exact=True).click()
    expect(page.get_by_text("图片内容无效或已损坏，请重新导出 PNG/JPEG/WEBP。", exact=True)).to_be_visible()
    file_input.set_input_files(OUT / "reference.png")
    page.wait_for_timeout(400)
    settle(page)
    page.get_by_role("button", name="使用这张草图", exact=True).click()
    settle(page)
    expect(page.get_by_text("参考文件 SHA-256：", exact=False)).to_be_visible()
    send(page, "矩形安装底板，四角各一个等径通孔，长度200毫米")
    expect(page.get_by_role("button", name="确认本版需求并生成", exact=True)).to_be_disabled()
    snap(page, "04-image-and-missing.png")
    send(page, "宽度120毫米，板厚6毫米，孔径8毫米，孔心距边15毫米，Q235B，数量2")
    acknowledge(page, image=True)
    expect(page.get_by_text("V1 对应当前已确认需求", exact=False)).to_be_visible(timeout=45000)
    expect(tab.get_by_text("本次检查全部通过", exact=False)).to_be_visible()
    snap(page, "05-confirmed-v1.png")
    with page.expect_download() as download:
        page.get_by_role("button", name="下载本版完整归档", exact=True).click()
    download.value.save_as(OUT / "V1.zip")

    send(page, "宽度130毫米")
    expect(page.get_by_text("宽存在冲突，请选择实际采用值。", exact=True)).to_be_visible()
    expect(page.get_by_text("V1 已过期", exact=False)).to_be_visible()
    snap(page, "06-conflict-and-stale.png")
    tab.get_by_text(re.compile(r"^130(?:\.0)? mm · 宽度130毫米$")).click()
    settle(page)
    page.get_by_role("button", name="确认此项选择", exact=True).click()
    expect(page.get_by_text("宽存在冲突，请选择实际采用值。", exact=True)).not_to_be_visible()
    settle(page)
    send(page, "还要两条长槽")
    expect(page.get_by_text("尚未落实的要求", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="确认本版需求并生成", exact=True)).to_be_disabled()
    send(page, "还缺什么？")
    expect(page.get_by_text("尚未落实的要求", exact=True)).to_be_visible()
    snap(page, "07-unsupported-retained.png")
    for expander in page.get_by_text("这项不再需要？明确撤回", exact=True).all():
        expander.click()
    # The local path above introduces exactly one slot requirement.
    page.get_by_role("textbox", name="撤回原因", exact=True).fill("本版明确不制作长槽，后续另行设计")
    page.get_by_role("textbox", name="撤回原因", exact=True).press("Tab")
    settle(page)
    page.get_by_role("button", name="撤回此项要求", exact=True).click()
    expect(page.get_by_text("尚未落实的要求", exact=True)).not_to_be_visible()
    settle(page)
    acknowledge(page, image=True)
    expect(page.get_by_text("V2 对应当前已确认需求", exact=False)).to_be_visible(timeout=45000)
    snap(page, "08-revised-v2.png")

    page.get_by_role("combobox", name="图纸版本", exact=True).click()
    page.get_by_role("option", name="V1", exact=True).click()
    expect(page.get_by_text("V1 已过期", exact=False)).to_be_visible()
    page.get_by_text("原有规则 / CSV", exact=True).click()
    expect(page.get_by_role("textbox", name="底板需求", exact=True)).to_be_visible()
    snap(page, "09-legacy-entry.png")
    page.get_by_text("自由商量（新）", exact=True).click()
    expect(page.get_by_role("heading", name="上传草图，商量后生成 CAD", exact=True)).to_be_visible()
    settle(page)
    page.set_viewport_size({"width": 390, "height": 844})
    snap(page, "10-mobile-workbench.png")
    page.get_by_role("textbox", name="说说你的需求或补充", exact=True).scroll_into_view_if_needed()
    page.screenshot(path=str(OUT / "11-mobile-conversation.png"))
    dimensions = page.evaluate("({viewport:innerWidth,width:document.documentElement.scrollWidth,main:document.querySelector('[data-testid=stMain]').scrollWidth})")
    assert dimensions["width"] <= dimensions["viewport"] + 2, dimensions
    assert dimensions["main"] <= dimensions["viewport"] + 2, dimensions
    assert not errors, errors
    (OUT / "results.json").write_text(json.dumps({"page_errors": errors, "mobile": dimensions,
                                                "screenshots": sorted(p.name for p in OUT.glob("[0-9][0-9]-*.png")),
                                                "paid_api_calls": 0}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Three tabs, image/error, missing/conflict, unsupported retention, confirmation, versions and mobile checked.")
    browser.close()
