"""Compare declared Curio capabilities without starting drivers or inspecting logins."""

import argparse
import sys
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]


def column(spec):
    features = spec.features
    program = spec.program
    flags = [name for name, value in asdict(features).items() if value is True]
    components = [
        item.id if item.bundled else f"{item.id} (外部)" for item in program.components
    ]
    return {
        "连接 / 分组": f"{features.connections} / {features.group_by}",
        "路由": spec.routes,
        "方法": ", ".join(features.methods) or "—",
        "登录类型": spec.login_kind or "—",
        "Key 类型": spec.key_profile.kind if spec.key_profile else "—",
        "本机来源": "仅原生同步" if spec.routes == "native" else "有" if spec.local_sources else "无",
        "资源上限": ", ".join(sorted(spec.resources)) or "—",
        "已声明特性": ", ".join(flags) or "—",
        "额度类型": features.meter,
        "模型额度分组": "有" if spec.quota_group else "无",
        "入口": program.binary_name or program.entry,
        "组件顺序": ", ".join(components),
        "额外探测": "有" if program.probe else "无",
        "发布配置": f"{spec.release.profile} / {spec.release.catalog_id}",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ids", nargs="*", help="按给定顺序对照插件 ID，省略时列出全部")
    args = parser.parse_args()

    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT / "app/backend/src"))
    from harness_plugins.registry import BUILTINS

    ids = args.ids or BUILTINS.ids
    for name in ids:
        if not BUILTINS.get(name):
            parser.error(f"未注册 {name}，可选 {', '.join(BUILTINS.ids)}")
    columns = [column(BUILTINS.require(name)) for name in ids]
    if not columns:
        print("当前没有注册的 Harness")
        return
    print("| 声明 | " + " | ".join(ids) + " |")
    print("| --- " * (len(ids) + 1) + "|")
    for key in columns[0]:
        print(f"| {key} | " + " | ".join(row[key] for row in columns) + " |")


if __name__ == "__main__":
    main()
