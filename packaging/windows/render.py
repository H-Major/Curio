"""Export offline wizard artwork from a production build of the introduction."""

from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
DIST = HERE.parents[1] / "app/frontend/dist"


def prepare_workspace(page):
    # Both demos are lazy srcdoc frames. Moving an iframe would unload its Vue app.
    showcase = page.locator("#devices .computer iframe")
    showcase.scroll_into_view_if_needed()
    page.wait_for_function("typeof document.querySelector('#devices .computer iframe').renderDemo === 'function'")
    showcase.evaluate("""frame => frame.renderDemo({
      scene: {}, model: {id: "codex", page: "harness"}
    })""")
    showcase.content_frame.get_by_test_id("harness-option-dsh").wait_for()
    showcase.evaluate("""frame => {
      frame.menuChoices = [...frame.contentDocument.querySelectorAll('[data-testid^="harness-option-"]')];
    }""")

    screen = page.locator("#preview .computer iframe")
    screen.scroll_into_view_if_needed()
    frame = screen.element_handle().content_frame()
    frame.locator(".machine-strip").wait_for()
    screen.evaluate("""screen => {
      screen.renderDemo({scene: {
        draft: '', asked: true, acknowledgment: '好的，我来确认一下。',
        sent: true, replied: true, read: true, done: true, files: true,
        result: '已修复，测试通过。'
      }});
      screen.contentDocument.documentElement.dataset.curioChrome = 'windows';
    }""")
    frame.locator(".right-sidebar-inline textarea").wait_for()
    frame.add_style_tag(
        content="""
        * {transition:none!important; animation:none!important}
        :root {--font-sans:'Segoe UI','Microsoft YaHei',sans-serif; --font-mono:Consolas,monospace}
        .right-sidebar-inline {width:318px!important}
        /* Start with the request to contact the Linux agent. */
        [data-message-scroll] > div > :first-child {display:none}
        .machine-shell::after {
            content:'−　 □　 ×'; position:fixed; right:18px; top:5px;
            color:#ccc; font:17px/24px 'Segoe UI',sans-serif;
        }
        [data-testid="composer-options"] {bottom:10px; left:16px}
        [data-field="harness"]::after {
            content:''; position:absolute; left:62%; top:55%; width:22px; height:24px;
            background:center/contain no-repeat url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 23 25'%3E%3Cpath fill='white' stroke='black' stroke-width='1.6' stroke-linejoin='round' d='M2 2L19 13L11 14L7 22Z'/%3E%3C/svg%3E");
            filter:drop-shadow(0 2px 2px #0006);
        }
        /* The interactive panel is anchored to the icon inside the card. For
           the static illustration keep both cards visible at full width. */
        [data-testid="composer-options-subpanel"] {left:calc(100% + 8px)!important}
    """
    )
    frame.get_by_test_id("composer-harness").evaluate("button => button.click()")
    trigger = frame.get_by_test_id("harness-picker-trigger")
    trigger.dispatch_event("mouseenter")
    frame.get_by_test_id("harness-option-opencode").wait_for()
    screen.evaluate(r"""screen => {
      const doc = screen.contentDocument;
      const text = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT);
      while (text.nextNode()) {
        const node = text.currentNode;
        node.data = node.data.replaceAll('MacBook Pro', 'Windows')
            .replace('/Users/mia/Projects/', 'C:\\Projects\\');
      }
      // The conversation fixture has only two connected Harnesses. Take the
      // remaining choices from the full list in the product introduction.
      const choices = document.querySelector('#devices .computer iframe').menuChoices;
      const list = doc.querySelector('.subpanel-floating .choice-group');
      for (const choice of choices) {
        if (!doc.querySelector('[data-testid="' + choice.dataset.testid + '"]'))
          list.append(choice.cloneNode(true));
      }
      const main = doc.querySelector('[data-testid="composer-options"]').getBoundingClientRect();
      const flyout = doc.querySelector('.subpanel-floating').getBoundingClientRect();
      if (flyout.left < main.right || flyout.right > doc.documentElement.clientWidth)
        throw new Error('Harness menu overlaps the options panel or is clipped');
      return doc.fonts.ready;
    }""")


def render(browser):
    page = browser.new_page(
        viewport={"width": 1280, "height": 900}, reduced_motion="reduce"
    )
    origin = "https://curio.test/"
    page.route(
        "**/*",
        lambda route: route.abort()
        if not route.request.url.startswith(origin)
        else route.fulfill(
            path=DIST / (route.request.url[len(origin) :].split("?")[0] or "index.html")
        ),
    )
    page.add_init_script("localStorage.setItem('curio.intro.language', 'zh-CN')")
    page.goto(origin)
    page.locator("#preview .computer .workspace").wait_for()
    # Keep CSS variables and scoped styles while isolating each layer from the page.
    page.evaluate("""() => {
      const root = document.querySelector('.overview');
      const card = document.querySelector('.author.signature');
      card.querySelector('p').remove();
      card.querySelector('img').remove();
      root.append(document.querySelector('.sky'), card);
    }""")
    page.add_style_tag(
        content="""
        html, body, #app, #root, #overview {background:transparent!important; overflow:hidden; height:100%}
        #overview::before, #overview::after {display:none}
        * {transition:none!important; animation:none!important}
        #overview > * {visibility:hidden}
        #overview :is(.signature, .sky, #preview) {
            position:fixed; inset:0 auto auto 0; margin:0; z-index:1;
        }
        #overview .signature {
            zoom:3; font-family:'Segoe UI','Microsoft YaHei',sans-serif;
            background:none; border-color:transparent; backdrop-filter:none;
        }
        #overview .signature a {
            margin-bottom:0; grid-template-columns:1fr auto;
            grid-template-areas:'name role' 'profile profile';
        }
        #overview .signature .name {color:#a3b1c9}
        #overview .signature .role {align-self:center; color:#92a2bd}
        #preview > :not(.stage) {display:none}
        #preview .stage {width:100%; margin:0}
        #preview .computer {width:1060px; height:660px; border-radius:26px;
            border:3px solid #b4d7ffac; box-shadow:0 12px 25px #03143970}
        #preview .display {--preview-scale:1!important}
        #preview {width:1120px; height:720px; padding:30px}
        /* Keep the intro sky and paths. Shift the right-hand glow toward blue
           and leave the upper half dark enough for small installer text. */
        #overview .sky {
            width:1491px; height:1246px; mask:none; filter:brightness(.65);
            --brand-wave-lilac:#83b9ff;
            --brand-wave-violet:#948eff;
        }
        #overview .stars {top:0; height:85%}
        #overview .light {
            background:
              radial-gradient(ellipse 37% 26% at 18% 59%, #54c6ff78, transparent),
              radial-gradient(ellipse 50% 22% at 44% 63%, #267cff99, transparent),
              radial-gradient(ellipse 40% 32% at 82% 52%, #357eeeaa, transparent);
        }
        #overview .waves {bottom:115px; translate:none; height:595px; opacity:.82}
    """
    )

    def capture(selector, name):
        layer = page.locator(selector)
        layer.evaluate("el => el.style.visibility='visible'")
        if name == "workspace":
            prepare_workspace(page)
        layer.screenshot(path=HERE / f"{name}.png", omit_background=True)
        layer.evaluate("el => el.style.visibility='hidden'")

    # Reuse the public developer link as one transparent native button face.
    card = page.locator(".author.signature")
    page.evaluate("document.fonts.ready")
    capture(".signature", "developer-zhcn")
    card.locator(".role").evaluate("el => el.textContent = 'Developer'")
    capture(".signature", "developer-english")
    capture("#preview", "workspace")
    page.set_viewport_size({"width": 1491, "height": 1246})
    capture(".sky", "blue-sky")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        render(browser)
        browser.close()
