"""WebView2 hooks for the pinned pywebview renderer, installed before it navigates."""

from pathlib import Path


def install(client):
    from webview.platforms import edgechromium

    class CurioEdge(edgechromium.EdgeChrome):
        def on_webview_ready(self, sender, args):
            if not args.IsSuccess:
                client.failed.set()
                return
            try:
                environment = sender.CoreWebView2.Environment
                if not Path(str(environment.UserDataFolder)).samefile(client.store):
                    raise ValueError("Unexpected profile")
                super().on_webview_ready(sender, args)
            except Exception:  # noqa: BLE001 - isolate optional native UI failures
                client.failed.set()

        def on_navigation_start(self, sender, args):
            args.Cancel = True
            if client.launch.owns(str(args.Uri)):
                args.Cancel = False

        def on_new_window_request(self, sender, args):
            args.Handled = True
            client.external(str(args.Uri), bool(args.IsUserInitiated))

        def on_navigation_completed(self, sender, args):
            if not args.IsSuccess:
                if not client.visible.is_set():
                    client.failed.set()
                return
            super().on_navigation_completed(sender, args)

    edgechromium.EdgeChrome = CurioEdge


def about(window, version):
    from System import Action
    from System.Windows.Forms import MessageBox

    window.native.Invoke(
        Action(
            lambda: MessageBox.Show(window.native, f"Curio · v{version}", "关于 Curio")
        )
    )


def zoom(window, scale):
    from System import Action

    form = window.native
    form.Invoke(Action(lambda: setattr(form.webview, "ZoomFactor", scale)))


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
