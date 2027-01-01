"""Register bundled fonts in the current WebView document without a file server."""

import base64
from pathlib import Path
from uuid import uuid4

FACES = (("Geist", 900), ("JetBrains Mono", 800), ("Noto Sans SC", 900))
# Bound each native script call. Only the last block may have base64 padding.
BLOCK = 3 * 128 * 1024

# A full reload can start a new transfer before the previous callback finishes.
# Bind each batch to its own document and keep the data out of the page URL.
BEGIN = """(key => {
    if (!document.documentElement.hasAttribute('data-curio-desktop') || document.curioFonts)
        return false;
    document.curioFonts = {
        [key]: {
            parts: [],
            register(family, maximum) {
                const style = document.createElement('style');
                style.textContent = `@font-face {
                    font-family: "${family}";
                    font-weight: 100 ${maximum};
                    font-display: swap;
                    src: url(data:font/woff2;base64,${this.parts.join('')}) format("woff2");
                }`;
                this.parts = [];
                document.head.append(style);
                if (family === 'JetBrains Mono') {
                    document.fonts.load('14px "JetBrains Mono"').then(faces => {
                        if (!faces.length) return;
                        document.documentElement.dataset.curioMono = '';
                        document.dispatchEvent(new Event('curio-mono-ready'));
                    }).catch(() => {});
                }
            }
        }
    };
    return true;
})"""


def install(window, directory: Path):
    key = uuid4().hex
    batch = f"document.curioFonts?.['{key}']"
    try:
        if not window.run_js(f"{BEGIN}('{key}')"):
            return
        for family, maximum in FACES:
            path = directory / (family.replace(" ", "") + "-Variable.woff2")
            try:
                with path.open("rb") as font:
                    while block := font.read(BLOCK):
                        data = base64.b64encode(block).decode("ascii")
                        if not window.run_js(f"{batch}?.parts.push('{data}')"):
                            return
            except OSError:
                window.run_js(f"{batch}?.parts.splice(0).length")
                continue
            window.run_js(f"{batch}?.register('{family}', {maximum})")
        window.run_js(f"delete {batch}")
    except Exception:  # noqa: BLE001 - a closing WebView may reject scripts
        return
