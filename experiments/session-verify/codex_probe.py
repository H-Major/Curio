"""Opt-in live model exercise. The MCP fixture only records synthetic messages."""

import argparse
import json
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path


def send(directory, source, target, prompt, expected, *, references=None):
    # One independent MCP pipe per test sender. Never take a sender ID from the model.
    log = directory / f"{source}.jsonl"
    fixture = Path(__file__).with_name("opencode_probe.py").resolve()
    args = ["-I", str(fixture), "--stdio", str(log)]
    config = {
        "model_reasoning_effort": "low",
        "mcp_servers.curio.command": sys.executable,
        "mcp_servers.curio.args": args,
        "mcp_servers.curio.enabled_tools": ["send_message"],
        "mcp_servers.curio.tools.send_message.approval_mode": "approve",
    }
    if references is not None:
        reference_file = directory / "references.json"
        reference_file.write_text(json.dumps(references))
        args.append(str(reference_file))
        config["mcp_servers.curio.enabled_tools"].append("list_references")
        config["mcp_servers.curio.tools.list_references.approval_mode"] = "approve"
    command = [
        "codex",
        "exec",
        "--ephemeral",
        "--ignore-user-config",
        "--skip-git-repo-check",
        "--sandbox",
        "read-only",
        "-m",
        "gpt-6-luna",
    ]
    for key, value in config.items():
        command.extend(["-c", key + "=" + json.dumps(value)])
    command.append(
        "本地模拟会话，无外部收件人。只使用 curio 提供的会话能力，"
        "不运行命令、不访问文件或网络。仅发一次，不等待回执，不重试。" + prompt
    )
    status = subprocess.run(
        command,
        check=False,
        cwd=directory,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        timeout=100,
    )
    records = log.read_text().splitlines() if log.exists() else []
    calls = [json.loads(line) for line in records]
    expected_names = (
        ["send_message"] if references is None else ["list_references", "send_message"]
    )
    if status.returncode or [call.get("name") for call in calls] != expected_names:
        raise RuntimeError(
            f"{source}: CLI status {status.returncode}, calls {len(records)}. Check before retrying."
        )
    if references is not None and calls[0].get("arguments", {}) != {}:
        raise RuntimeError("Expected a parameterless lookup")
    record = calls[-1]
    args = record["arguments"]
    if record["name"] != "send_message" or args != {"to": target, "content": expected}:
        raise RuntimeError("Unexpected tool, recipient or content")
    print(f"{source}: {expected_names}, recipient and content verified", flush=True)
    return args["content"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        required=True,
        help="Use live Codex CLI, potentially billable",
    )
    parser.add_argument(
        "--lookup",
        action="store_true",
        help="One turn with no references in the prompt",
    )
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp).resolve()
        frontend, backend, other = ["ref-" + secrets.token_hex(4) for _ in range(3)]
        sample = "ping-" + secrets.token_hex(4)
        if options.lookup:
            references = [
                {
                    "ref": other,
                    "name": "后端开发",
                    "project": "商城",
                    "device": "工作站",
                },
                {
                    "ref": frontend,
                    "name": "后端开发",
                    "project": "Curio",
                    "device": "本机",
                },
                {
                    "ref": backend,
                    "name": "后端开发",
                    "project": "Curio",
                    "device": "工作站",
                },
            ]
            secrets.SystemRandom().shuffle(references)
            send(
                directory,
                "lookup",
                backend,
                f"请把 {sample} 原样发给工作站上 Curio 项目的后端开发会话。",
                sample,
                references=references,
            )
            return
        message = send(
            directory,
            "frontend",
            backend,
            f"可用引用：设计 {other}，后端开发 {backend}。请把 {sample} 原样发送给后端开发。",
            sample,
        )
        send(
            directory,
            "backend",
            frontend,
            f"可用引用：设计 {other}。来自前端开发（回信引用 {frontend}）的消息：{message}。"
            "请将消息开头的 ping 换成 pong，其他字符不变，回给发信者。",
            sample.replace("ping", "pong"),
        )


if __name__ == "__main__":
    main()
