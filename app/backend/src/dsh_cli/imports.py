"""Static, bounded extraction of dsh routes. No plugin evaluation or dotenv expansion."""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from yaml.events import AliasEvent
from yaml.nodes import MappingNode

from codex_programs.paths import local_path
from private_files import is_link

from .profiles import OFFICIAL, Model, Protocol, Route, digest


class Loader(yaml.SafeLoader):
    depth = 0
    count = 0

    def compose_node(self, parent, index):
        self.depth += 1
        self.count += 1
        if self.check_event(AliasEvent) or self.depth > 24 or self.count > 12000:
            raise ValueError("unsupported YAML")
        node = super().compose_node(parent, index)
        self.depth -= 1
        if isinstance(node, MappingNode):
            keys = [k.value for k, v in node.value]
            if len(keys) != len(set(keys)):
                raise ValueError("duplicate key")
        return node


def read(path: Path):
    if is_link(path):
        raise ValueError("link")
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_size > 1024**2:
        raise ValueError("size")
    return yaml.load(path.read_bytes(), Loader=Loader)


def grant(record):
    if isinstance(record, dict) and record.get("kind") == "grant":
        p = record.get("payload")
        if (
            isinstance(p, dict)
            and p.get("version") == 1
            and p.get("issuer") == "https://platform.deepseek.com"
            and isinstance(p.get("token"), str)
            and p["token"]
        ):
            return {
                "kind": "grant",
                "payload": {k: p[k] for k in ("version", "issuer", "token")},
            }
    return None


def mask(key):
    return (
        ("••••" + (key[-4:] if len(key) > 8 else "")) if isinstance(key, str) else None
    )


@dataclass
class Item:
    profile: str
    name: str
    route: Route
    credential: str | dict | None = field(repr=False)
    reason: str | None = None
    identity: str | None = None
    masked: str | None = None
    balance: dict | None = None

    @property
    def source(self):
        return digest([self.profile, self.name, self.route.kind])

    @property
    def binding(self):
        return [self.source, self.route.model_dump(), self.credential]


def providers(patches):
    dictionary = {}
    inserts = {}
    for patch in patches:
        if not isinstance(patch, dict):
            continue
        config = patch.get("config", {})
        if not isinstance(config, dict):
            continue
        if patch.get("id") == "llm-pi-ai":
            dictionary = {} if patch.get("disabled") else config.get("providers", {})
        if (
            patch.get("id") == "llm-deepseek"
            and config.get("baseURL")
            and not patch.get("disabled")
        ):
            inserts["deepseek-override"] = {**config, "api": "anthropic-messages"}
        for row in patch.get("insert", []):
            if not isinstance(row, dict) or row.get("disabled"):
                continue
            c = row.get("config", {})
            if (
                row.get("name") == "@deepseek-ai/dsh-llm-pi-ai/provider"
                and isinstance(c, dict)
                and isinstance(c.get("provider"), str)
            ):
                inserts[c["provider"]] = c
    return {**dictionary, **inserts}


def custom(label, name, c, refs, records, *, native=False):
    protocol_table: dict[str, Protocol] = {
        "openai-completions": "openai_chat",
        "anthropic-messages": "anthropic_messages",
    }
    protocol = protocol_table.get(c.get("api"))
    ref = c.get("apiKeyEnv")
    record = records.get("llm-pi-ai/" + name)
    key = None
    if ref:
        key = refs.get(ref)
        if not key or ref == "DEEPSEEK_API_KEY":
            raise ValueError("missing reference")
    elif record:
        if (
            record.get("kind") != "api-key"
            or not record.get("key")
            or record.get("env")
        ):
            raise ValueError("unsupported login")
        key = record["key"]
    if (
        not protocol
        or c.get("headers")
        or (key and (not isinstance(key, str) or key == refs.get("DEEPSEEK_API_KEY")))
    ):
        raise ValueError("unsupported route")
    models = [
        Model(
            id=m["id"],
            label=m.get("name"),
            context_window=m.get("contextWindow"),
            efforts=list(m.get("reasoningEfforts", {})),
        )
        for m in c["models"]
    ]
    route = Route.model_validate(
        {
            "kind": "custom",
            "protocol": protocol,
            "base_url": c["baseURL"],
            "models": models,
        },
        context={"native": native},
    )
    if key and (key in route.model_dump_json() or key in label or key in name):
        raise ValueError("embedded credential")
    return Item(label, name, route, key, masked=mask(key))


def _unreadable(label):
    return Item(
        label,
        "profile",
        Route.model_construct(kind="custom"),
        None,
        "无法读取这项配置",
    )


def collect(*, native=False) -> list[Item]:
    items = []
    try:
        _collect(items, native=native)
    except (OSError, TypeError, ValueError, yaml.YAMLError):
        if not native:
            raise
        # The account and Key have their own fixed official routes. A broken
        # optional profile cannot invalidate them. Never infer custom routes
        # from a partial store, or treat their secrets as official credentials.
        items.append(_unreadable("dsh"))
    return items[:256]


def _collect(items, *, native):
    home = local_path(Path(os.environ.get("DSH_HOME") or Path.home() / ".dsh"))
    doc = read(home / ".credentials.yaml") or {}
    if not isinstance(doc, dict) or (doc and doc.get("version") != 1):
        raise ValueError("format")
    refs = doc.get("refs") or {}
    records = doc.get("records") or {}
    if isinstance(records, dict) and (token := grant(records.get(OFFICIAL))):
        items.append(Item("dsh", "account", Route(kind="account"), token))
    key = refs.get("DEEPSEEK_API_KEY") if isinstance(refs, dict) else None
    if isinstance(key, str) and key:
        items.append(
            Item("dsh", "api_key", Route(kind="api_key"), key, masked=mask(key))
        )
    if not isinstance(refs, dict) or not isinstance(records, dict):
        raise TypeError("format")
    profiles = home / "profiles"
    base = read(home / "cordis.patch.yml") or []
    paths = (
        [
            p
            for p in profiles.iterdir()
            if not is_link(p) and p.is_dir() and re.fullmatch(r"[\w.-]{1,64}", p.name)
        ]
        if profiles.is_dir() and not is_link(profiles)
        else []
    )
    seen = set()
    for path in sorted(paths)[:32] or [None]:
        label = path.name if path else "dsh"
        try:
            rows = (read(path / "cordis.patch.yml") or []) if path else []
            for name, c in providers([*rows, *base]).items():
                if not isinstance(name, str) or not re.fullmatch(r"[\w.-]{1,80}", name):
                    continue
                try:
                    item = custom(label, name, c, refs, records, native=native)
                    signature = digest([item.route.model_dump(), item.credential])
                    if signature in seen:
                        continue
                    seen.add(signature)
                    items.append(item)
                except (KeyError, ValueError, TypeError, AttributeError):
                    items.append(
                        Item(
                            label,
                            name,
                            Route.model_construct(kind="custom"),
                            None,
                            "无法识别这项配置的接口、模型或密钥，请手动添加",
                        )
                    )
        except (ValueError, TypeError, AttributeError, OSError, yaml.YAMLError):
            items.append(_unreadable(label))
