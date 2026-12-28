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
    # Keep CSS variables and scoped styles while isolating each layer from the page.
    page.evaluate("""() => {
      const root = document.querySelector('.overview');
      const avatar = document.querySelector('.author img');
      const mark = document.querySelector('.masthead a img[width="19"]');
      root.replaceChildren(document.querySelector('#preview'), document.querySelector('.sky'),
                           avatar, mark);
      document.body.replaceChildren(root);
      avatar.id = 'avatar';
      mark.id = 'mark';
    }""")
    page.add_style_tag(
        content="""
        html, body, #overview {background:transparent!important; overflow:hidden; height:100%}
        #overview::before, #overview::after {display:none}
        * {transition:none!important; animation:none!important}
        #overview > * {position:fixed; inset:0 auto auto 0; margin:0; visibility:hidden}
        #avatar {height:96px; width:96px; border:3px solid #ffffff45; border-radius:50%}
        #mark {height:48px; width:48px}
        #preview .frame {width:1080px; height:540px; border-radius:26px;
            border:3px solid #b4d7ffac; box-shadow:0 12px 25px #03143970}
        #preview .toolbar {display:none}
        #preview .screen {height:534px!important; width:100%}
        #preview .display {zoom:1!important}
        #preview {width:1140px; height:600px; padding:30px}
        #preview .workspace {font-family:'Segoe UI','Microsoft YaHei',sans-serif}
        #overview .sky {width:1100px; height:780px; mask:none; z-index:0}
        .sky .stars {top:0; height:80%}
        .sky .light {opacity:1; transform:scale(1.12)}
        .sky .waves {bottom:155px; translate:none; height:385px}
    """
    )

    def capture(selector, name):
        layer = page.locator(selector)
        layer.evaluate("el => el.style.visibility='visible'")
        if name == "workspace":
            page.get_by_text("新聊天", exact=True).first.wait_for()
            page.locator("#preview .pane").last.wait_for()
            page.evaluate("document.fonts.ready")
        layer.screenshot(path=HERE / f"{name}.png", omit_background=True)
        layer.evaluate("el => el.style.visibility='hidden'")

    capture("#avatar", "avatar")
    capture("#mark", "github")
    capture("#preview", "workspace")
    page.add_style_tag(content=".sky .waves, .sky .stars {display:none}")
    capture(".sky", "aurora")
    page.add_style_tag(
        content="""
        #overview .sky {background:transparent}
        .sky .light {display:none}
        .sky .stars {display:block}
    """
    )
    capture(".sky", "stars")
    page.add_style_tag(
        content="""
        #overview .sky {background:transparent; height:385px}
        .sky .light, .sky .stars {display:none}
        .sky .waves {display:block; bottom:0}
    """
    )
    capture(".sky", "waves")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        render(browser)
        browser.close()
