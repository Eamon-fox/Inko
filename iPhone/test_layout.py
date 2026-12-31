"""Optional mobile layout checks, using a local fixture and simulated visual viewport."""
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="msedge")
    page = browser.new_page(is_mobile=True, has_touch=True, locale="zh-CN")
    page.set_default_timeout(2500)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    def route(r):
        name = r.request.url.split("?")[0].rsplit("/",1)[-1] or "input.html"
        if name in {"input.html","input.js","drop.js"}:
            r.fulfill(path=ROOT/name)
        else:
            r.fulfill(json="1"*32)
    page.route("**/*", route)
    page.add_init_script("""localStorage.setItem('inko.input.key','a'.repeat(64));
        window.keyboard = h => {
          Object.defineProperty(visualViewport,'height',{configurable:true,value:h});
          visualViewport.dispatchEvent(new Event('resize'));
        }""")
    for width,height,visible in [(320,568,310),(360,740,409),(375,812,450),(402,874,510),
                                 (430,932,570),(844,390,174),(667,375,155)]:
        page.set_viewport_size(dict(width=width,height=height))
        page.goto("https://localhost/input/")
        page.wait_for_selector("#state.online",state="attached")
        q = page.locator
        rect = lambda selector: q(selector).bounding_box()
        enter = '[data-key=enter]'
        erase = '[data-key=backspace]'
        assert rect(enter) and rect(erase) and not rect("#dismiss")
        box = q("footer textarea")
        box.tap()
        assert not rect(enter) and not rect(erase) and rect("#dismiss")
        box.fill("草稿一\n草稿二")
        # Both heights may change together, or a resize may never arrive.
        page.set_viewport_size(dict(width=width,height=visible))
        assert not rect(enter) and not rect(erase) and rect("#dismiss")
        page.set_viewport_size(dict(width=width,height=height))
        page.evaluate("h=>keyboard(h)",visible)
        assert not rect(enter) and not rect(erase) and rect("#dismiss")
        assert rect("#pad")["height"] >= 30 and rect("#rail")["width"]>=44
        assert max(rect(s)["y"]+rect(s)["height"] for s in ("footer","nav")) <= visible+1
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        for k in ("copy","paste","tab","left","right","rightAlt"):
            assert rect("[data-key="+k+"]")["y"]==rect("#dismiss")["y"]
        print(width,visible,rect("#pad")["height"])
        assert rect("#dismiss")["x"] > rect("[data-key=right]")["x"]
        box.press("End")
        box.press("Enter")
        box.press("Backspace")
        q("#dismiss").tap()
        page.evaluate("keyboard(innerHeight)")
        assert box.input_value()=="草稿一\n草稿二"
        assert rect(enter) and rect(erase) and not rect("#dismiss")
        q("#expand").tap()
        assert rect(enter) and not rect(erase) and not rect("footer")
        q("#expand").tap()
        assert not rect(enter) and not rect(erase) and rect("#dismiss")
        q("#dismiss").tap()
        assert rect(enter) and rect(erase)
    assert not errors,errors
    browser.close()
