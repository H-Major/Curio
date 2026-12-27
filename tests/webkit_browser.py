"""Run the account flows in Linux WebKit with a disposable GnuTLS trust store."""

import asyncio
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from account_browser import exercise
from browser_instance import Instance, LocalTLS, browser_environment, issue
from listeners import Entry
from playwright.async_api import Error, async_playwright
from starlette.datastructures import Headers

# Playwright's Linux WebKit uses the system trust bundle, not Chromium's NSS.
# Expose just the test CA to this browser. Keep the app, server key and user
# profile out of the mount namespace. There is no certificate bypass flag.
LAUNCH = r"""#!/bin/sh
set -eu
exec /usr/bin/bwrap --die-with-parent --unshare-pid \
    --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib \
    --symlink usr/lib64 /lib64 --dev /dev --proc /proc --tmpfs /tmp \
    --ro-bind /etc/hosts /etc/hosts --ro-bind /etc/nsswitch.conf /etc/nsswitch.conf \
    --ro-bind /etc/fonts /etc/fonts --ro-bind /etc/ld.so.cache /etc/ld.so.cache \
    --ro-bind "$WEBKIT_DIR" /browser --ro-bind "$TEST_CA" /etc/ssl/certs/ca-certificates.crt \
    --dir "$HOME" --chdir "$HOME" -- /browser/pw_run.sh "$@"
"""


async def run(tmp, pw):
    ui = Instance(tmp)
    ui.tls = LocalTLS.load()
    launcher = tmp / "browser"
    launcher.write_text(LAUNCH)
    launcher.chmod(0o700)
    other = tmp / "untrusted"
    other.mkdir(mode=0o700)
    issue(other)

    async def start(ca):
        env = browser_environment(Path("/tmp/profile"))
        env.update(
            PATH="/usr/bin:/bin",
            TEST_CA=str(ca),
            WEBKIT_DIR=str(Path(pw.webkit.executable_path).resolve().parent),
        )
        return await pw.webkit.launch(env=env, executable_path=str(launcher))

    required = {
        ("POST", "/api/v1/auth/setup"),
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/auth/logout-all"),
        ("POST", "/api/v1/auth/refresh"),
        ("PATCH", "/api/v1/settings"),
    }
    invalid = set()
    entry = Entry.__call__

    async def observe(self, scope, receive, send):
        # Examine the unmodified wire headers, never store URL parameters,
        # request bodies, header values, session IDs or credentials.
        if scope["type"] == "http" and scope["path"].startswith("/api/v1/"):
            headers = Headers(scope=scope)
            method = scope["method"]
            refs = headers.getlist("referer")
            if method == "GET":
                if refs:
                    invalid.add("read referrer")
            else:
                required.discard((method, scope["path"]))
                if refs not in ([], [ui.base + "/"]):
                    invalid.add("write referrer")
                if headers.getlist("origin") != [ui.base]:
                    invalid.add("write origin")
        return await entry(self, scope, receive, send)

    async with ui.mount():
        control = await start(other / "ca")
        try:
            page = await control.new_page()
            try:
                await page.goto(ui.base + "/login")
            except Error as exc:
                assert "certificate" in str(exc).lower()
            else:
                raise AssertionError("WebKit accepted an untrusted server")
        finally:
            await control.close()
        ui.browser = await start(tmp / "ca")
        try:
            print("WebKit", ui.browser.version, flush=True)
            with patch.object(Entry, "__call__", observe):
                await exercise(ui)
        finally:
            await ui.browser.close()
    assert not invalid, invalid
    assert not required, required
    print("WebKit TLS, same-origin writes and referrer checks passed", flush=True)


async def main():
    with tempfile.TemporaryDirectory(prefix="curio-webkit-") as root:
        tmp = Path(root)
        env = {k: v for k, v in os.environ.items() if not k.startswith("CURIO_")}
        env.update(issue(tmp), CURIO_DATA=str(tmp / "instance"), CURIO_HTTPS="on")
        with patch.dict(os.environ, env, clear=True):
            async with async_playwright() as pw:
                await run(tmp, pw)


if __name__ == "__main__":
    asyncio.run(main())
