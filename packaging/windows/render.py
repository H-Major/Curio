"""Export offline wizard artwork from a production build of the introduction."""

from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
DIST = HERE.parents[1] / "app/frontend/dist"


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
            path=DIST / (route.request.url[len(origin) :] or "index.html")
        ),
    )
    page.goto(origin)
    page.locator("#preview .workspace").wait_for()
    # Follow the desktop tour before isolating the workspace from the live page.
    preview = page.locator("#preview")
    for selector in (
        '.workspace-header [role="switch"]',
        '[data-tour-project="dev"]',
        '[data-tour-thread="dev-fix"]',
        '[data-testid="demo-right-sidebar-toggle"]',
        '[data-tour-tab="files"]',
    ):
        preview.locator(selector).click()
    page.mouse.move(0, 0)
    # Keep CSS variables and scoped styles while isolating each layer from the page.
    page.evaluate("""() => {
      const root = document.querySelector('.overview');
      const preview = document.querySelector('#preview');
      // Keep the website's hover illustration, including its cursor and selection.
      const showcase = document.querySelector('#harnesses .stage');
      showcase.querySelector('.composer').remove();
      preview.append(showcase);
      const card = document.querySelector('.author.signature');
      card.querySelector('p').remove();
      card.querySelector('img').remove();
      root.replaceChildren(preview, document.querySelector('.sky'), card);
      document.body.replaceChildren(root);
    }""")
    page.add_style_tag(
        content="""
        html, body, #overview {background:transparent!important; overflow:hidden; height:100%}
        #overview::before, #overview::after {display:none}
        * {transition:none!important; animation:none!important}
        #overview > * {position:fixed; inset:0 auto auto 0; margin:0; visibility:hidden}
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
        #preview .frame {width:1060px; height:660px; border-radius:26px;
            border:3px solid #b4d7ffac; box-shadow:0 12px 25px #03143970}
        #preview .toolbar {display:none}
        #preview .stage {
            position:absolute; z-index:10; width:32.5rem; background:none;
            margin:0; border:0; padding:0; pointer-events:none;
            font-family:'Segoe UI','Microsoft YaHei',sans-serif;
        }
        #preview .screen {height:654px!important; width:100%}
        #preview .display {zoom:1!important}
        #preview {width:1120px; height:720px; padding:30px}
        #preview .workspace {font-family:'Segoe UI','Microsoft YaHei',sans-serif}
        /* Keep the intro sky and paths. Shift the right-hand glow toward blue
           and leave the upper half dark enough for small installer text. */
        #overview .sky {
            width:1491px; height:1246px; mask:none; z-index:0;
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
            layer.locator('[aria-label="示例文件树"]').wait_for()
            page.evaluate("document.fonts.ready")
            # Anchor the options panel over the project composer, leaving room for its flyout.
            layer.evaluate("""preview => {
              const stage = preview.querySelector('.stage');
              const composer = preview.querySelector('.pane .composer-surface');
              const trigger = composer.querySelector('.harness-trigger').getBoundingClientRect();
              const bounds = preview.getBoundingClientRect();
              stage.style.left = (trigger.right - bounds.left - stage.querySelector('.card').offsetWidth) + 'px';
              stage.style.bottom = (bounds.bottom - composer.getBoundingClientRect().top + 8) + 'px';
            }""")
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
