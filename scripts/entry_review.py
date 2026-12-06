"""Browser smoke review for the two-entry workbench."""
from pathlib import Path
from io import BytesIO

from playwright.sync_api import expect, sync_playwright
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out" / "entry-review"
OUT.mkdir(parents=True, exist_ok=True)


def ready(page):
    page.locator('[data-testid="stApp"][data-test-script-state="notRunning"]').wait_for(timeout=30000)
    assert page.get_by_role("tab").count() == 2
    assert page.get_by_role("tab", name="出图").count() == 1
    assert page.get_by_role("tab", name="验图").count() == 1
    assert page.locator('[data-testid="stException"]').count() == 0


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(channel="msedge", headless=True)
    for width, height, suffix in [(1440, 900, "desktop"), (390, 844, "mobile")]:
        page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
        page.goto("http://127.0.0.1:8501", wait_until="domcontentloaded")
        ready(page)
        page.screenshot(path=str(OUT / f"model-{suffix}.png"), full_page=True)
        page.get_by_text("手动填写", exact=True).first.click()
        ready(page)
        expect(page.get_by_text("可编辑确认单", exact=True)).to_be_visible()
        page.screenshot(path=str(OUT / f"manual-{suffix}.png"), full_page=True)
        page.get_by_text("模型出图", exact=True).first.click()
        expect(page.get_by_text("模型出图方式", exact=True)).to_be_visible()
        page.get_by_text("照片生成", exact=True).first.click()
        expect(page.get_by_text("上传单零件平面工程图照片", exact=True)).to_be_visible()
        photo = Image.new("RGB", (400, 260), "white")
        draw = ImageDraw.Draw(photo)
        draw.rectangle((45, 35, 355, 225), outline="black", width=3)
        draw.ellipse((95, 85, 125, 115), outline="black", width=3)
        sample = BytesIO()
        photo.save(sample, "PNG")
        page.locator('[role="tabpanel"]:visible input[type="file"]').set_input_files(
            {"name": "sample.png", "mimeType": "image/png", "buffer": sample.getvalue()})
        expect(page.get_by_text("去阴影 / 黑白化后", exact=True)).to_be_visible()
        expect(page.get_by_text("视觉服务尚未配置。", exact=False)).to_be_visible()
        ready(page)
        page.screenshot(path=str(OUT / f"photo-{suffix}.png"), full_page=True)
        page.get_by_role("tab", name="验图").click()
        ready(page)
        page.screenshot(path=str(OUT / f"audit-{suffix}.png"), full_page=True)
        print(suffix, "OK", "horizontal overflow", page.evaluate("document.documentElement.scrollWidth > innerWidth + 2"))
        page.close()
    browser.close()
