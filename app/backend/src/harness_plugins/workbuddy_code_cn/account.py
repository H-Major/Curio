"""Use the IDE's scoped managed login. Only the vendor SDK opens its credentials."""

import os
import sys
from importlib import import_module
from pathlib import Path

from account_programs import host_files, inventory
from db import Fault, require
from personal_connections.native_sources import Candidate
from personal_credentials import Profile
from personal_credentials.safe import VaultError, check_path, decode

from .spec import ID, NAME

AUTH_ID = "Tencent-Cloud.genie-ide-cn"
SCHEME = "codebuddycn"
ORIGIN = "https://copilot.tencent.com"


def shared():
    root = Path.home()
    if sys.platform == "win32":
        root /= "AppData/Local"
    elif sys.platform == "darwin":
        root /= "Library/Application Support"
    else:
        root /= ".local/share"
    return root / "CodeBuddyExtension/Data/Public"


def owned(path):
    # This is the IDE's public data area, not the Curio vault. Never read the
    # login file. Only the installed SDK can check that the account is valid.
    check_path(path)
    if sys.platform == "win32":
        from windows_files import current_sid

        security = import_module("win32security")
        descriptor = security.GetNamedSecurityInfo(
            str(path), security.SE_FILE_OBJECT, security.OWNER_SECURITY_INFORMATION
        )
        owner = security.ConvertSidToStringSid(descriptor.GetSecurityDescriptorOwner())
        require(owner == current_sid(), "PERMISSION_DENIED", 403)
    else:
        require(path.lstat().st_uid == os.getuid(), "PERMISSION_DENIED", 403)


def login():
    folder = shared() / "auth"
    marker = folder / f"{AUTH_ID}@{SCHEME}.info"
    if not marker.exists() or marker.with_name(marker.name + ".logged-out").exists():
        return None
    owned(folder)
    owned(marker)
    host_files.regular(marker)
    return marker


def sources():
    if login():
        yield Candidate(
            Profile(alias=NAME, provider=ID, kind=ID, purpose="oauth"),
            None,
            SCHEME,
            host_login=True,
        )


def matches(product, version):
    if not isinstance(product, dict):
        return False
    auth = product.get("authentication")
    if not isinstance(auth, dict):
        return False
    attrs = auth.get("attributes")
    return (
        isinstance(attrs, dict)
        and auth.get("id") == AUTH_ID
        and attrs.get("sharedAuthFileScope") == SCHEME
        and attrs.get("platform") == "ide"
        and product.get("productName") == "CodeBuddy"
        and product.get("platform") == "CodeBuddyIDE"
        and product.get("productVersion") == version
        and product.get("endpoint") == ORIGIN
        and product.get("deploymentType") == "SaaS"
        and not {
            "include",
            "productConfigPathEnv",
            "productConfigEnv",
            "replacements",
        }.intersection(product)
    )


def merged_product(template, snapshot, version):
    # Keep routing, tools, system instructions and auth settings from the
    # pinned installation. Pick up only catalog facts from the IDE snapshot.
    require(
        template.get("commit") and template.get("commit") == snapshot.get("commit"),
        "WORKBUDDY_PRODUCT_REQUIRED",
        503,
    )
    for name in ("$schema", "productConfigPathEnv", "productConfigEnv"):
        template.pop(name, None)
    template["productVersion"] = version
    # Preserve the IDE's published catalog policy: a second config resolution
    # can replace the signed-in model set with the SDK's generic defaults.
    if isinstance(snapshot.get("config", {}).get("disabled"), bool):
        template["config"]["disabled"] = snapshot["config"]["disabled"]
    for flag in ("SmartModel", "ModelFreeQuota", "ModelBusyStatus"):
        enabled = snapshot.get("productFeatures", {}).get(flag)
        if isinstance(enabled, bool):
            template["productFeatures"][flag] = enabled
    if "modelTiers" in snapshot:
        template["modelTiers"] = snapshot["modelTiers"]
    attrs = template["authentication"]["attributes"]
    require(
        attrs.get("sharedAuthFileScope") in ("uriScheme", SCHEME), "LOGIN_REQUIRED", 403
    )
    attrs["sharedAuthFileScope"] = SCHEME
    require(matches(template, version), "LOGIN_REQUIRED", 403)
    fields = {
        "id",
        "name",
        "vendor",
        "maxOutputTokens",
        "maxInputTokens",
        "supportsToolCall",
        "supportsImages",
        "disabledMultimodal",
        "maxAllowedSize",
        "isDefault",
        "tags",
        "supportsReasoning",
        "onlyReasoning",
        "reasoning",
        "contextWindow",
        "disabled",
        "canDisableThinking",
        "relatedModels",
        "credits",
        "labels",
    }
    template["models"] = [
        {k: v for k, v in m.items() if k in fields} for m in snapshot["models"]
    ]
    ids = {m["id"] for m in template["models"]}
    models = next(
        (a.get("models") for a in snapshot["agents"] if a.get("name") == "cli"), None
    )
    require(
        isinstance(models, list) and all(isinstance(m, str) for m in models),
        "CATALOG_UNAVAILABLE",
        503,
    )
    assert isinstance(models, list)
    for a in template["agents"]:
        if a.get("name") == "cli":
            a["models"] = [m for m in models if m in ids]
    return template


def authorized_product(program):
    version = program.version
    try:
        marker = login()
        require(marker, "LOGIN_REQUIRED", 403)
        root = shared() / "codebuddy-terminal/product"
        owned(root)
        # The IDE rotates snapshots, sometimes during a background refresh.
        candidates = sorted(
            root.glob("resolved-product-*.json"),
            key=lambda p: p.lstat().st_mtime_ns,
            reverse=True,
        )
        for path in candidates[:32]:
            try:
                owned(path)
                info = host_files.regular(path)
                if info.st_size > 4 * 1024**2:
                    continue
                with host_files.read_file(path, host_files.stamp(info)) as file:
                    data = file.read(info.st_size + 1)
                    if len(data) != info.st_size or host_files.stamp(
                        os.fstat(file.fileno())
                    ) != host_files.stamp(info):
                        continue
                    doc = decode(data)
            except (OSError, ValueError, VaultError):
                continue
            if (
                isinstance(doc, dict)
                and doc.get("schemaVersion") == 1
                and doc.get("kind") == "resolved"
                and matches(doc.get("configuration"), version)
            ):
                template = inventory.read_metadata(program.script.parent / "ide.json")
                if template.get("commit") == doc["configuration"].get("commit"):
                    return marker, merged_product(
                        template, doc["configuration"], version
                    )
    except (OSError, VaultError, TypeError, KeyError, AttributeError):
        pass
    raise Fault("WORKBUDDY_PRODUCT_REQUIRED", 503)
