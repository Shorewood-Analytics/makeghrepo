"""Run the real browser module from disk and on an intercepted HTTPS origin."""

from pathlib import Path

from playwright.sync_api import expect, sync_playwright


with sync_playwright() as playwright:
    browser = playwright.webkit.launch()
    for case in ("file", "mobile", "software", "missing"):
        options = {} if case == "file" else playwright.devices["iPhone 13"]
        page = browser.new_page(**options)
        requests = []

        def intercept(route):
            path = route.request.url.removeprefix("https://workflow.invalid/")
            requests.append((path, route.request.method))
            if path in ("", "app.js", "style.css", "runtime-v0.1.0.js"):
                route.fulfill(path=Path("web") / (path or "index.html"))
            else:
                route.abort()

        if case == "software":
            page.add_init_script("""
              Object.defineProperty(navigator, "gpu", { value: undefined });
              const original = HTMLCanvasElement.prototype.getContext;
              HTMLCanvasElement.prototype.getContext = function (kind, ...args) {
                return kind === "2d" ? original.call(this, kind, ...args) : null;
              };
            """)
        if case == "missing":
            page.add_init_script("globalThis.WebAssembly = undefined")
        if case == "file":
            page.goto(Path("web/index.html").resolve().as_uri())
        else:
            page.route("**/*", intercept)
            page.goto("https://workflow.invalid/")
        field = page.get_by_role("textbox", name="Up to 1,024 Unicode characters")
        button = page.get_by_role("button", name="Measure")
        output = page.get_by_role("status")
        expect(field).to_be_visible()
        expect(button).to_be_visible()
        field.fill("one 二")
        if case == "file":
            field.press("Tab")
            expect(button).to_be_focused()
            button.press("Enter")
        else:
            button.tap()
        if case == "missing":
            expect(output).to_contain_text("unavailable")
        else:
            expect(output).to_have_text("5 characters · 2 words")
            assert page.evaluate("Workflow.version") == "0.1.0"
            assert page.evaluate("Workflow.measure({text: '🌱 two'})") == {"characters": 5, "words": 2}
            if case == "software":
                expect(page.locator("canvas")).to_have_attribute("data-renderer", "canvas")
            field.fill("a" * 1025)
            button.click()
            expect(output).to_contain_text("at most 1,024")
        assert all(method == "GET" for _, method in requests)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.close()
    browser.close()
