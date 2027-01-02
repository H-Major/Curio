"""WebView2 hooks for the pinned pywebview renderer, installed before it navigates."""

import os
import re
from contextlib import suppress
from pathlib import Path


def set_taskbar_identity(form, launcher):
    from pythoncom import VT_LPWSTR
    from win32com.propsys import propsys, pscon

    store = propsys.SHGetPropertyStoreForWindow(
        form.Handle.ToInt64(), propsys.IID_IPropertyStore
    )
    values = {
        pscon.PKEY_AppUserModel_RelaunchCommand: f'"{launcher}"',
        pscon.PKEY_AppUserModel_RelaunchDisplayNameResource: "Curio",
        pscon.PKEY_AppUserModel_RelaunchIconResource: f"{launcher},0",
        pscon.PKEY_AppUserModel_ID: "Curio.Desktop",
    }

    def clear(_sender, _args):
        for key in values:
            with suppress(Exception):
                store.SetValue(key, propsys.PROPVARIANTType(None))

    form.FormClosed += clear
    for key, value in values.items():
        store.SetValue(key, propsys.PROPVARIANTType(value, VT_LPWSTR))


def install(client):
    from webview.platforms import edgechromium

    from . import windows_caption

    root = os.getenv("CURIO_APP_ROOT")
    launcher = Path(root) / "Curio.exe" if root else None

    class CurioEdge(edgechromium.EdgeChrome):
        def on_webview_ready(self, sender, args):
            if not args.IsSuccess:
                client.failed.set()
                return
            try:
                environment = sender.CoreWebView2.Environment
                if not Path(str(environment.UserDataFolder)).samefile(client.store):
                    raise ValueError("Unexpected profile")
                # The launcher path is available only in the Windows package.
                with suppress(Exception):
                    if launcher is not None and launcher.is_file():
                        set_taskbar_identity(self.form, launcher)
                with suppress(Exception):
                    client.caption = windows_caption.install(self.form, self.webview)
                    if client.caption is not None:
                        client.chrome = "windows"
                super().on_webview_ready(sender, args)
            except Exception:  # noqa: BLE001 - isolate optional native UI failures
                client.failed.set()

        def on_script_notify(self, sender, args):
            # Accept only a CSS color from the existing local document.
            message = args.get_WebMessageAsJson()
            if message.startswith('"curio-caption:'):
                match = re.fullmatch(r'"curio-caption:#([0-9a-fA-F]{6})"', message)
                if (
                    match
                    and client.chrome == "windows"
                    and client.launch.owns(str(args.Source))
                ):
                    with suppress(Exception):
                        windows_caption.set_color(self.form, match[1])
                return
            super().on_script_notify(sender, args)

        def on_navigation_start(self, sender, args):
            args.Cancel = True
            if client.launch.owns(str(args.Uri)):
                args.Cancel = False

        def on_new_window_request(self, sender, args):
            args.Handled = True
            client.external(str(args.Uri), bool(args.IsUserInitiated))

        def on_navigation_completed(self, sender, args):
            if not args.IsSuccess:
                if not client.ready.is_set():
                    client.failed.set()
                return
            super().on_navigation_completed(sender, args)

    edgechromium.EdgeChrome = CurioEdge


def confirm(window, message):
    import System.Windows.Forms as forms
    from System import Action

    answer = []

    def prompt():
        answer.append(
            forms.MessageBox.Show(
                window.native,
                message,
                "Curio",
                forms.MessageBoxButtons.YesNo,
                forms.MessageBoxIcon.Warning,
                forms.MessageBoxDefaultButton.Button2,
            )
            == forms.DialogResult.Yes
        )

    window.native.Invoke(Action(prompt))
    return bool(answer and answer[0])
