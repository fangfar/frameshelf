"""Exercise the gallery with a synthetic local library. Run with Python and Playwright."""
import argparse
import json
import statistics
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright


def library(groups=2100):
    local, remote = [], []
    for n in range(groups):
        section = "春装" if n % 2 else "冬装"
        title = f"{section}上衣 {n}"
        path = f"素材库/服饰/{section}/{n}/封面.jpg"
        zh = f"{title} 针织 白裙 平视 柔光。" * 4
        image = dict(id=path, name=title, thumb=f"/thumb/{n}", url=f"/image/{n}",
                     terms=title, description=zh, en="", zh=zh, stars=0)
        local.append(dict(id=f"group-{n}", name=title, section=section, images=[image],
                          category="服饰", subcategory="服饰"))
        if n % 3:
            remote.append([f"ref{n}", title, section, f"W-{n}", "", 1, zh, "",
                           [["正面", "", path, 0]], "", "", ""])
    return json.dumps(dict(groups=local, folder="素材库", posewear={"costume": remote},
                           sections={"服饰": ["冬装", "春装"]}), ensure_ascii=False)


def run(web, channel, executable=None):
    data = library()
    with sync_playwright() as pw, pw.chromium.launch(channel=None if executable else channel, executable_path=executable) as browser:
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def respond(route):
            path = urlsplit(route.request.url).path
            if path in ("/", "/style.css", "/app.js"):
                file = web / (path[1:] or "index.html")
                return route.fulfill(path=file)
            if path == "/api/library":
                return route.fulfill(content_type="application/json", body=data)
            if path == "/api/workflow":
                return route.fulfill(json={"counts": {}})
            if path in ("/api/final", "/api/history"):
                query = parse_qs(urlsplit(route.request.url).query)
                current = int(query["page"][0])
                total = 1200 if path == "/api/final" else 25
                folder = "成图" if path == "/api/final" else "工作台成图"
                start = (current - 1) * 24
                items = [f"/image/{folder}/系列{n // 100}/{n:04}.jpg" for n in range(start, min(start + 24, total))]
                return route.fulfill(json=dict(page=current, pages=(total + 23) // 24, total=total, items=items))
            if path.startswith(("/thumb/", "/image/")):
                return route.fulfill(content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"/>')
            return route.fulfill(status=404)

        page.route("**/*", respond)
        page.add_init_script("""
          const readJson = Response.prototype.json;
          Response.prototype.json = async function() {
            const data = await readJson.call(this);
            if (new URL(this.url).pathname === '/api/library') window.catalogReady = performance.now();
            return data;
          };
          const firstCards = new MutationObserver(() => {
            if (window.catalogReady && document.querySelector('#posewear-items > article')) {
              window.firstCardsMs = performance.now() - window.catalogReady;
              firstCards.disconnect();
            }
          });
          firstCards.observe(document, {childList: true, subtree: true});
        """)
        startup = []
        for _ in range(5):
            page.goto("http://workbench.test/")
            page.wait_for_function("typeof firstCardsMs === 'number'")
            startup.append(page.evaluate("firstCardsMs"))
        assert page.locator("#count").inner_text() == "2100 项"
        assert page.locator("#posewear-items > article").count() == 24
        first = page.locator("#posewear-items strong").first.inner_text()
        page.click("#posewear-next")
        assert page.locator("#posewear-items strong").first.inner_text() != first
        page.click("#studio-open")
        page.click("#resume-gallery")
        page.wait_for_selector("#posewear-page")
        assert "第 2 /" in page.locator("#posewear-page").inner_text()
        page.click("#posewear-prev")
        assert page.locator("#posewear-items strong").first.inner_text() == first
        page.set_viewport_size({"width": 320, "height": 700})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.click("#directory-toggle")
        assert page.locator("#workflow-nav").is_visible()
        page.click("#directory-toggle")
        page.set_viewport_size({"width": 1280, "height": 720})
        page.fill("#posewear-query", "W-1001")
        assert page.locator("#count").inner_text() == "1 项"
        page.fill("#posewear-query", "根本没有的分类")
        assert page.locator("#count").inner_text() == "0 项"
        page.click("#clear-gallery-filters")
        assert page.locator("#count").inner_text() == "2100 项"
        page.locator("#photo-conditions summary").click()
        page.select_option("#photo-camera", "平视")
        page.select_option("#photo-light", "柔光")
        assert page.locator("#count").inner_text() == "2100 项"
        page.select_option("#photo-camera", "仰拍")
        assert page.locator("#count").inner_text() == "0 项"
        page.click("#studio-open")
        page.click("#resume-gallery")
        page.wait_for_selector("#photo-light")
        assert page.locator("#photo-light").input_value() == "柔光"
        assert page.locator("#photo-camera").input_value() == "仰拍"
        assert page.locator("#count").inner_text() == "0 项"
        page.click("#clear-gallery-filters")
        assert page.locator("#count").inner_text() == "2100 项"
        assert page.locator("#clear-conditions").is_disabled()
        samples = page.evaluate("""() => {
          const result = {browse: [], search: [], page: []};
          for (let i = 0; i < 21; i++) {
            for (const [name, action] of [
              ['browse', () => selectView(upstreamView)],
              ['search', () => { $('posewear-query').value = '春装'; $('posewear-query').oninput(); }],
              ['page', () => $('posewear-next').onclick()]
            ]) {
              const start = performance.now();
              action();
              result[name].push(performance.now() - start);
            }
            $('posewear-query').value = '';
            posewearPage = 0;
          }
          return result;
        }""")
        page.locator('[href="#archive"]').click()
        page.wait_for_selector("#final-cards article")
        assert page.locator("#navigation").is_hidden()
        assert page.locator("#workflow-nav a").count() == 8
        assert page.locator("#count").inner_text() == "1200 张"
        assert page.locator("#final-cards article").count() == 24
        nav = page.get_by_role("navigation", name="成图分页")
        nav.get_by_role("button", name="下一页").click()
        page.wait_for_selector('#final-cards a[href$="/0024.jpg"]')
        assert "0024.jpg" in page.locator("#final-cards article").first.inner_text()
        nav.get_by_role("button", name="上一页").click()
        page.wait_for_selector('#final-cards a[href$="/0000.jpg"]')
        assert "0000.jpg" in page.locator("#final-cards article").first.inner_text()
        page.click("#studio-open")
        page.locator(".studio-history summary").click()
        page.wait_for_selector("#history a")
        assert page.locator("#history a").count() == 24
        history_nav = page.get_by_role("navigation", name="生成记录分页")
        history_nav.get_by_role("button", name="下一页").click()
        page.wait_for_selector('#history a[href$="/0024.jpg"]')
        assert page.locator("#history a").count() == 1
        assert history_nav.get_by_role("button", name="下一页").is_disabled()
        page.locator("#history a").click()
        assert page.locator("#photo-preview").is_visible()
        page.keyboard.press("Escape")
        mixed = json.loads(data)
        for n, role in [(0, "人脸"), (3, "人脸"), (6, "氛围感"), (9, "氛围感")]:
            group = mixed["groups"][n]
            group.update(name=f"{role}{n}", category=role, subcategory=role)
            if role == "人脸":
                cover = group["images"][0]
                cover["character_view"] = "正脸"
                group["images"].append(dict(cover, id=cover["id"] + "-side", character_view="侧面整体"))
        # Older folders sometimes have only a numbered side-view filename.
        side = mixed["groups"][0]["images"][1]
        del side["character_view"]
        side["id"] = side["id"].rsplit("/", 1)[0] + "/3-侧面整体.jpg"
        data = json.dumps(mixed, ensure_ascii=False)
        page.goto("http://workbench.test/")
        page.wait_for_selector("#posewear-items article")
        grid = page.locator("#posewear-items")
        inspector = page.locator("#inspector")
        assert inspector.is_visible()
        assert page.locator("#library > .section-heading + #navigation").is_visible()
        assert page.locator("#inspector-name").inner_text() == "人脸0"
        assert page.evaluate("recent.length + posewearRecent.length") == 0
        assert page.locator("#inspector-preview img").get_attribute("src").startswith("/thumb/")
        page.locator("#inspector-angles button").nth(1).click()
        assert page.locator("#inspector-pick").is_hidden()
        page.click("#inspector-detail")
        assert page.locator("#detail").is_visible()
        assert page.locator("#pick").is_hidden()
        page.keyboard.press("Escape")
        page.locator("#inspector-angles button").first.click()
        page.click("#inspector-pick")
        assert page.locator("#picked-count").inner_text() == "1"
        page.click("#inspector-pick")
        assert page.locator("#picked-count").inner_text() == "0"
        grid.locator(".posewear-card .card-open").first.click()
        assert grid.locator(".posewear-card [aria-current=true]").count() == 1
        page.click("#inspector-star")
        assert page.locator("#inspector-star").inner_text() == "已收藏"
        page.click("#inspector-star")
        page.click("#inspector-preview a")
        assert page.locator("#photo-preview").is_visible()
        page.keyboard.press("Escape")
        page.set_viewport_size({"width": 320, "height": 700})
        page.wait_for_selector("#library > .section-heading + #navigation")
        assert inspector.is_hidden()
        grid.locator(".posewear-card .card-open").first.click()
        assert page.locator("#posewear-detail").is_visible()
        page.keyboard.press("Escape")
        page.set_viewport_size({"width": 1280, "height": 720})
        page.wait_for_selector("#inspector")

        page.click("#batch-mode")
        assert inspector.is_hidden()
        grid.locator(".card-open").first.click()
        page.click("#posewear-next")
        assert page.locator("#batch-add").is_disabled()
        grid.locator(".card-open").first.click()
        page.fill("#posewear-query", "W-1001")
        assert page.locator("#batch-add").is_disabled()
        page.fill("#posewear-query", "")
        for n in (0, 1):
            grid.locator(".card-open").nth(n).click()
        page.click("#batch-mark")
        page.click('[data-view="收藏"]')
        page.wait_for_function("document.querySelector('#count').textContent === '2 项'")
        page.click('[data-view="全部参考"]')
        page.wait_for_function("document.querySelector('#count').textContent === '2100 项'")
        page.click("#batch-mode")
        for n in (0, 1, 2, 4, 6, 8):
            grid.locator(".card-open").nth(n).click()
        assert page.locator("#batch-count").inner_text() == "本页已选 6 项"
        page.click("#batch-add")
        assert page.locator("#picked-count").inner_text() == "6"
        page.reload()
        page.wait_for_function("document.querySelector('#picked-count').textContent === '6'")
        page.click("#studio-open")
        prompt = page.locator("#combined").input_value()
        assert "人脸3" in prompt and "人脸0" not in prompt
        assert "同一人物辅助视图" in prompt
        assert "氛围感9" in prompt and "氛围感6" not in prompt
        assert page.locator(".slot-reference").count() == 6
        page.select_option("#mode", "tryon")
        prompt = page.locator("#combined").input_value()
        assert "冬装上衣 12" in prompt and "春装上衣 1" not in prompt
        page.locator('.slot-reference button[aria-label^="移除 人脸3"]').click()
        assert "人脸0" in page.locator("#combined").input_value()
        page.click("#clear-combined")
        page.click("#resume-gallery")
        controls = grid.locator(".card:not(.posewear-card) .add")
        controls.nth(0).click()
        controls.nth(1).click()
        assert controls.nth(0).get_attribute("aria-pressed") == "false"
        assert controls.nth(1).get_attribute("aria-pressed") == "true"
        assert page.evaluate("""async () => {
          const original = window.fetch;
          const requests = [];
          window.fetch = () => new Promise(resolve => requests.push(resolve));
          try {
            const old = loadCatalog(), current = loadCatalog();
            const reply = folder => ({ok: true, json: async () => ({folder, groups: [], posewear: {}})});
            requests[1](reply('新图库'));
            await current;
            requests[0](reply('旧图库'));
            await old;
            return materialFolder === '新图库';
          } finally {
            window.fetch = original;
          }
        }""")
        assert not errors, errors
        samples["firstCards"] = startup
        return {name: round(statistics.median(values[1:]), 2) for name, values in samples.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--web", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--channel", default="msedge")
    parser.add_argument("--executable", help="Path to a local Chromium executable")
    args = parser.parse_args()
    print(run(args.web, args.channel, args.executable))
