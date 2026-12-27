"""Windows Evergreen WebView2 detection, shared with optional desktop setup."""


def evergreen() -> bool:
    import winreg

    clients = (
        r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    )
    for root, view in (
        (winreg.HKEY_CURRENT_USER, 0),
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
    ):
        try:
            with winreg.OpenKey(root, clients, 0, winreg.KEY_READ | view) as key:
                value = winreg.QueryValueEx(key, "pv")[0]
            if int(str(value).split(".")[0]) > 0:
                return True
        except (OSError, ValueError):
            continue
    return False
