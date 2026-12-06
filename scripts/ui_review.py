"""在运行中的应用上做交互检查并保存截图；需 playwright + Chromium。

先运行 unittest，再执行本脚本。截图和检查记录写入 out/ui-review。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out" / "ui-review"
OUT.mkdir(parents=True, exist_ok=True)
sys.stdout.reconfigure(encoding="utf-8")


def snap(page, name, target=None):
    page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for()
    expect(page.locator('[data-stale="true"]')).to_have_count(0)
    if target:
        page.locator(target).evaluate("e => e.scrollIntoView({behavior:'instant',block:'start'})")
    page.screenshot(path=str(OUT / name))


def contrast(a, b):
    def lum(value):
        rgb = [int(value[i:i+2], 16) / 255 for i in (1, 3, 5)]
        rgb = [x/12.92 if x <= .04045 else ((x+.055)/1.055)**2.4 for x in rgb]
        return sum(x*w for x, w in zip(rgb, (.2126, .7152, .0722)))
    values = sorted([lum(a), lum(b)])
    return round((values[1] + .05) / (values[0] + .05), 2)


def overflow(page):
    return page.evaluate("""() => {
      const main=document.querySelector('[data-testid="stMain"]');
      const elements=[...document.querySelectorAll('*')];
      for(const e of [...elements]) if(e.shadowRoot) elements.push(...e.shadowRoot.querySelectorAll('*'));
      return { viewport:innerWidth, document:document.documentElement.scrollWidth, main:main.scrollWidth,
        offenders:elements.filter(e=>{
          const r=e.getBoundingClientRect();
          if (!r.width || r.left<0 || r.right<=innerWidth+2 || getComputedStyle(e).position==='absolute') return false;
          // A child inside a bounded code scroller can extend beyond the viewport
          // without causing page overflow. Respect the actual clipping ancestor.
          for(let parent=e.parentElement;parent;parent=parent.parentElement){
            const rect=parent.getBoundingClientRect(),style=getComputedStyle(parent);
            if(['auto','scroll','hidden','clip'].includes(style.overflowX) && rect.right<=innerWidth+2 && rect.right<r.right) return false;
          }
          return true;
        }).slice(0,8).map(e=>({tag:e.tagName,cls:e.className,right:e.getBoundingClientRect().right})) };
    }""")


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1440, "height": 1100}, reduced_motion="reduce")
    page.set_default_timeout(15000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    base_url = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8501"
    page.goto(base_url, wait_until="networkidle")
    expect(page.locator("#hero-drawing svg")).to_be_visible()
    expect(page.locator("#compare")).not_to_be_visible()
    expect(page.locator("#demo-dialog")).to_have_count(0)
    expect(page.get_by_text("简洁之下，细节俱全。", exact=True)).to_have_count(0)
    for tab in page.get_by_role("tab").all():
        label = tab.locator("p")
        assert label.evaluate("e=>parseFloat(getComputedStyle(e).fontSize)") >= 18
        assert label.evaluate("e=>parseFloat(getComputedStyle(e).fontWeight)") >= 600
    page.locator('[data-workflow="上传 DXF 验收"]').click()
    expect(page.get_by_role("tab", name="上传 DXF 验收", exact=True)).to_have_attribute("aria-selected", "true")
    page.locator('[data-workflow="生成并验收"]').click()
    expect(page.get_by_role("tab", name="生成并验收", exact=True)).to_have_attribute("aria-selected", "true")
    page.locator("#settings-button").click()
    sidebar = page.locator('[data-testid="stSidebar"]')
    expect(sidebar).to_have_attribute("data-collapsed", "false")
    settings_colors = {}
    for mode, label in [("light", "浅色"), ("dark", "深色")]:
        sidebar.get_by_text(label, exact=True).click()
        expect(page.locator("html")).to_have_attribute("data-forge-theme", mode)
        for name, value in [("蓝色", "#0066cc" if mode == "light" else "#73b7ff"),
                            ("靛蓝", "#5146b8" if mode == "light" else "#b6aaff"),
                            ("青绿", "#08736d" if mode == "light" else "#69d2c6")]:
            sidebar.get_by_role("combobox", name="主题色", exact=True).click()
            page.get_by_role("option", name=name, exact=True).click()
            page.wait_for_function("v => getComputedStyle(document.documentElement).getPropertyValue('--accent').trim() === v", arg=value)
            tokens = page.locator("html").evaluate("e=>Object.fromEntries(['surface','accent','on-accent'].map(k=>[k,getComputedStyle(e).getPropertyValue('--'+k).trim()]))")
            ratio = contrast(tokens['accent'], tokens['surface'])
            button_ratio = contrast(tokens['on-accent'], tokens['accent'])
            assert min(ratio, button_ratio) >= 4.5
            settings_colors[f"{mode}-{name}"] = {"text":ratio,"button":button_ratio}
    sidebar.get_by_role("combobox", name="字体", exact=True).click()
    page.get_by_role("option", name="工程字体", exact=True).click()
    page.wait_for_function("getComputedStyle(document.documentElement).getPropertyValue('--forge-ui-font').includes('Consolas')")
    sidebar.get_by_role("combobox", name="字号", exact=True).click()
    page.get_by_role("option", name="大", exact=True).click()
    page.wait_for_function("getComputedStyle(document.documentElement).fontSize === '20px'")
    sidebar.get_by_text("减少透明效果", exact=True).click()
    expect(page.locator("html")).to_have_attribute("data-forge-solid", "true")
    snap(page, "settings-desktop.png")
    sidebar.get_by_role("button", name="恢复默认外观", exact=True).click()
    expect(sidebar.get_by_role("combobox", name="主题色", exact=True)).to_have_value("蓝色")
    expect(sidebar.get_by_role("combobox", name="字体", exact=True)).to_have_value("标准字体")
    page.wait_for_function("getComputedStyle(document.documentElement).fontSize === '16px'")
    sidebar.hover()
    sidebar.get_by_role("button", name="Collapse sidebar", exact=True).click()
    expect(sidebar).to_have_attribute("data-collapsed", "true")
    snap(page, "product-desktop.png", "#hero-heading")

    product_mobile = browser.new_page(viewport={"width":390,"height":844}, is_mobile=True, has_touch=True, reduced_motion="reduce")
    product_mobile.goto(base_url, wait_until="networkidle")
    product_mobile.locator("#settings-button").click()
    mobile_side = product_mobile.locator('[data-testid="stSidebar"]')
    expect(mobile_side).to_have_attribute("data-collapsed", "false")
    mobile_side.get_by_text("深色", exact=True).click()
    expect(product_mobile.locator("html")).to_have_attribute("data-forge-theme", "dark")
    snap(product_mobile, "settings-mobile.png")
    mobile_side.get_by_role("button", name="Collapse sidebar", exact=True).click()
    expect(mobile_side).to_have_attribute("data-collapsed", "true")
    expect(product_mobile.locator("#demo-dialog")).to_have_count(0)
    for name, filename in [("生成并验收", "product-generate-mobile.png"), ("上传 DXF 验收", "product-upload-mobile.png"), ("需求与参数表", "product-intake-mobile.png")]:
        product_mobile.get_by_role("tab", name=name, exact=True).click()
        assert product_mobile.get_by_role("tab", name=name, exact=True).locator("p").evaluate("e=>parseFloat(getComputedStyle(e).fontSize)") >= 16
        snap(product_mobile, filename, "#workspace")
    product_responsive = {"390": overflow(product_mobile)}
    product_mobile.set_viewport_size({"width":320,"height":844})
    product_responsive["320"] = overflow(product_mobile)
    product_mobile.close()
    print("正式页面已移除组件展示；设置侧边栏、六组配色、字体、字号、手机开关与业务入口检查通过。", flush=True)

    # Explicit developer preview keeps the original interactive showcase for design review.
    page.goto(base_url.rstrip("/") + "/?showcase=1", wait_until="networkidle")
    expect(page.locator("#hero-drawing svg")).to_be_visible()
    snap(page, "after-desktop.png")
    print("首页已打开，开始检查组件。", flush=True)

    # Template selection changes real vector geometry and then the Python workbench.
    page.locator('[data-part="plate"]').click()
    expect(page.locator("#paper-source")).to_have_text("plate_200x120.json")
    page.locator("#use-template").click()
    expect(page.get_by_role("radio", name="安装底板", exact=True).first).to_be_checked()
    expect(page.get_by_role("spinbutton", name="长度（mm）", exact=True).first).to_have_value("200.00")
    page.locator('[data-part="flange"]').click()
    page.locator("#use-template").click()
    expect(page.get_by_role("radio", name="法兰", exact=True).first).to_be_checked()

    page.locator("#save-demo").click()
    expect(page.locator("#button-feedback")).to_contain_text("设置已保存")
    page.locator("#demo-name").fill("界面测试底板")
    page.locator("#demo-material").select_option("304 不锈钢")
    page.locator("#demo-quantity").fill("3")
    page.get_by_role("button", name="应用到演示卡片", exact=False).click()
    expect(page.locator("#preview-name")).to_have_text("界面测试底板")
    expect(page.locator("#preview-meta")).to_contain_text("数量 3")
    page.locator("#preview-dialog").click()
    expect(page.get_by_role("dialog")).to_be_visible()
    snap(page, "dialog-desktop.png")
    # Native <dialog> keeps keyboard focus inside the modal.
    for _ in range(10):
        page.keyboard.press("Tab")
        assert page.locator("#demo-dialog").evaluate("d => d.contains(d.getRootNode().activeElement)")
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).not_to_be_visible()
    expect(page.locator("#preview-dialog")).to_be_focused()
    page.locator("#preview-dialog").click()
    page.locator("#dialog-name").fill("弹窗保存名称")
    page.get_by_role("button", name="保存名称", exact=True).click()
    expect(page.locator("#preview-name")).to_have_text("弹窗保存名称")
    page.locator("#more-menu").click()
    page.keyboard.press("ArrowDown")
    expect(page.locator("#clear-input")).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.locator("#action-menu")).not_to_be_visible()
    expect(page.locator("#more-menu")).to_be_focused()
    page.locator("#more-menu").click()
    page.locator("#fill-example").click()
    expect(page.locator("#demo-name")).to_have_value("法兰")
    page.locator("#tab-details").click()
    expect(page.locator("#demo-details")).to_be_visible()
    page.keyboard.press("ArrowLeft")
    expect(page.locator("#tab-card")).to_be_focused()
    expect(page.locator("#demo-preview")).to_be_visible()
    page.locator("#favorite-demo").click()
    expect(page.locator("#favorite-demo")).to_have_attribute("aria-pressed", "true")
    page.locator("#density-range").fill("40")
    expect(page.locator("#density-value")).to_have_text("40 px")
    page.locator('[data-symbol="scan"]').click()
    expect(page.locator("#symbol-feedback")).to_contain_text("回读")
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.locator('[data-token="accent"]').click()
    expect(page.locator(".color-detail")).to_contain_text("已复制")
    snap(page, "showcase-desktop.png", "#lab-heading")
    page.locator("#dark-switch").click()
    expect(page.locator("html")).to_have_attribute("data-forge-theme", "dark")
    colors = {}
    for theme in ("dark", "light"):
        if theme == "light":
            page.locator("#dark-switch").click()
        values = page.locator("html").evaluate("""e=>Object.fromEntries(['surface','text','muted','accent','on-accent','success','warning','danger'].map(k=>[k,getComputedStyle(e).getPropertyValue('--'+k).trim()]))""")
        colors[theme] = {"values": values, "ratios": {key: contrast(values[key], values["surface"]) for key in ("text", "muted", "accent", "success", "warning", "danger")}}
        colors[theme]["button_ratio"] = contrast(values["on-accent"], values["accent"])
        assert min(colors[theme]["ratios"].values()) >= 4.5
        assert colors[theme]["button_ratio"] >= 4.5
        snap(page, f"showcase-{theme}.png", "#lab-heading")
    page.locator("#solid-switch").click()
    expect(page.locator("html")).to_have_attribute("data-forge-solid", "true")
    assert page.locator('.site-header').evaluate('e=>getComputedStyle(e).backdropFilter') == 'none'
    page.locator("#reset-demo").click()
    expect(page.locator("#preview-name")).to_have_text("未命名零件")
    expect(page.locator("#demo-progress")).to_have_attribute("value", "0")
    expect(page.locator("#system-switch")).to_have_attribute("aria-checked", "true")
    print("组件交互、弹窗焦点、菜单键盘和颜色对比度已检查。", flush=True)

    # Real generation and download; audit result comes from the existing independent reader.
    page.get_by_role("tab", name="生成并验收", exact=True).click()
    snap(page, "tab-generate.png", "#workspace")
    expect(page.locator('[data-testid="stCaptionContainer"]').first).to_have_css('opacity', '1')
    page.locator('[role="tabpanel"]:visible').get_by_role("button", name="生成并验收", exact=True).click()
    expect(page.get_by_text("本次检查全部通过", exact=False)).to_be_visible(timeout=30000)
    with page.expect_download() as download:
        page.get_by_role("button", name="下载 DXF", exact=True).click()
    download.value.save_as(OUT / "ui-flange.dxf")
    snap(page, "generated-result.png", "#workspace")

    # The before mode restores the real old controls, preserving the result and values.
    page.locator("#compare").click()
    expect(page.get_by_role("heading", name="图纸验收台", exact=True)).to_be_visible()
    expect(page.get_by_text("本次检查全部通过", exact=False)).to_be_visible()
    snap(page, "before-interactive-desktop.png", "#workspace")
    page.get_by_role("spinbutton", name="外径（mm）", exact=True).first.fill("170")
    page.get_by_role("spinbutton", name="外径（mm）", exact=True).first.press("Tab")
    page.locator("#compare").click()
    expect(page.get_by_role("heading", name="开始一张新图纸。", exact=True)).to_be_visible()
    expect(page.get_by_role("spinbutton", name="外径（mm）", exact=True).first).to_have_value("170.00")
    expect(page.get_by_text("参数已更新，当前结果对应上次参数。", exact=True)).to_be_visible()

    page.get_by_role("tab", name="上传 DXF 验收", exact=True).click()
    snap(page, "tab-upload.png", "#workspace")
    page.locator('[role="tabpanel"]:visible input[type="file"]').set_input_files(OUT / "ui-flange.dxf")
    expect(page.get_by_text("文件检查完成，尺寸未验收。", exact=False)).to_be_visible()
    page.get_by_role("combobox", name="零件类型", exact=True).click()
    page.get_by_role("option", name="法兰", exact=True).click()
    page.get_by_role("button", name="开始尺寸验收", exact=True).click()
    expect(page.locator('[role="tabpanel"]:visible').get_by_text("本次检查全部通过", exact=False)).to_be_visible(timeout=30000)
    snap(page, "uploaded-result.png", "#workspace")

    page.get_by_role("tab", name="需求与参数表", exact=True).click()
    page.get_by_text("原有规则 / CSV", exact=True).click()
    page.get_by_role("combobox", name="需求识别方式", exact=True).click()
    page.get_by_role("option", name="规则识别", exact=True).click()
    snap(page, "tab-intake.png", "#workspace")
    page.get_by_role("textbox", name="底板需求", exact=True).fill("安装底板，长 200 毫米、宽 120 毫米、板厚 6 毫米，孔径 8 毫米，孔心距边 15 毫米，Q235B，数量 2。")
    page.get_by_role("button", name="发送", exact=True).click()
    page.get_by_role("button", name="确认参数并生成验收", exact=True).click()
    expect(page.locator('[role="tabpanel"]:visible').get_by_text("本次检查全部通过", exact=False)).to_be_visible(timeout=30000)
    snap(page, "intake-result.png", "#workspace")
    print("三个业务 tab、真实生成/上传验收、需求确认和前后切换已检查。", flush=True)

    # Compact width: navigation, three work tabs, card layout, and a real sheet.
    mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, reduced_motion="reduce")
    mobile.on("pageerror", lambda error: errors.append(str(error)))
    mobile.goto(page.url, wait_until="networkidle")
    expect(mobile.locator("#hero-drawing svg")).to_be_visible()
    snap(mobile, "after-mobile.png")
    compact = {"390": overflow(mobile)}
    mobile.locator("#mobile-menu-button").click()
    expect(mobile.locator("#mobile-menu")).to_be_visible()
    mobile.locator('#mobile-menu [data-scroll="workspace"]').click()
    expect(mobile.locator("#mobile-menu")).not_to_be_visible()
    for name, filename in [("生成并验收", "tab-generate-mobile.png"), ("上传 DXF 验收", "tab-upload-mobile.png"), ("需求与参数表", "tab-intake-mobile.png")]:
        mobile.get_by_role("tab", name=name, exact=True).click()
        snap(mobile, filename, "#workspace")
    mobile.locator("#preview-dialog").click()
    expect(mobile.get_by_role("dialog")).to_be_visible()
    snap(mobile, "dialog-mobile.png")
    mobile.get_by_role("button", name="取消", exact=True).click()
    mobile.locator("#dark-switch").click()
    expect(mobile.locator("html")).to_have_attribute("data-forge-theme", "dark")
    snap(mobile, "dark-mobile.png", "#hero-heading")
    snap(mobile, "dark-workspace-mobile.png", "#workspace")
    mobile.locator("#compare").click()
    expect(mobile.get_by_role("heading", name="图纸验收台", exact=True)).to_be_visible()
    snap(mobile, "before-mobile.png")
    mobile.locator("#compare").click()
    expect(mobile.locator("#hero-heading")).to_be_visible()
    mobile.set_viewport_size({"width":320,"height":844})
    compact["320"] = overflow(mobile)
    snap(mobile, "after-mobile-320.png", "#hero-heading")
    mobile.set_viewport_size({"width":780,"height":1024})
    compact["780"] = overflow(mobile)
    mobile.set_viewport_size({"width":390,"height":844})
    # 200% text enlargement is separate from the compact viewport test.
    mobile.evaluate("document.documentElement.style.fontSize='200%'")
    compact["390-text-200-percent"] = overflow(mobile)
    snap(mobile, "mobile-text-200-percent.png", "#lab-heading")
    assert not errors, errors
    for width, record in {**compact, **{f"product-{k}":v for k,v in product_responsive.items()}}.items():
        assert record["main"] <= record["viewport"]+2, (width, record)
        assert not record["offenders"], (width, record)
    report = {"javascript_errors": errors, "contrast": colors, "responsive": compact, "settings_contrast": settings_colors, "product_responsive": product_responsive, "screenshots": sorted(x.name for x in OUT.glob('*.png'))}
    (OUT / "review-results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    browser.close()
