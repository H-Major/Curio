"""The CN IDE's bundled SDK. No global CLI, account import or standalone download."""

import hashlib

from ..contracts import Component, Desktop, Features, HarnessSpec, Program, Release

ID = "workbuddy-code-cn"
NAME = "WorkBuddy Code CN"


def driver():
    from isolation import workbuddy_code_cn

    return workbuddy_code_cn


def native_sources():
    from .account import sources

    return sources()


def locations():
    from .desktop import installed

    return installed()


def verify(path):
    from .desktop import verify_source

    verify_source(path)


def project(path, **kwargs):
    from .desktop import project_sdk

    return project_sdk(path, **kwargs)


def selection(owner, cid, native):
    return f"wbcn:{cid}:" + hashlib.sha256(native.id.encode()).hexdigest()[:32]


SPEC = HarnessSpec(
    ID,
    NAME,
    Features("multiple", "connection", (), replace_text=True),
    Program(
        ID,
        (Component("node", bundled=False), Component(ID, ("node",))),
        script=True,
        desktop=Desktop(
            locations, lambda path: path.name == "product.json", verify, project=project
        ),
        environment=frozenset(
            {"CODEBUDDY_AUTH_FILE_PATH", "CODEBUDDY_DISABLE_PLUGIN_INSTALLS"}
        ),
    ),
    Release(ID, 1, "desktop_sdk", published=False),
    driver,
    selection,
    routes="native",
    native_sources=native_sources,
    login_host="",
    login_path="",
    login_kind="",
    login_provider="",
    native_sdk=driver,
    resources=frozenset({"attachments", "execution"}),
)
