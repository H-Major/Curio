"""Fixture-only MCP server. The driver supplies an immutable per-session manifest."""

import contextlib
import json
import os
import subprocess
import sys
from pathlib import Path

TOOL = {
    "name": "read_attachment",
    "description": "Read an authorized synthetic attachment by ID. Set ocr=true for a scanned document or image.",
    "inputSchema": {
        "type": "object",
        "properties": {"attachment_id": {"type": "string"}, "ocr": {"type": "boolean"}},
        "required": ["attachment_id"],
        "additionalProperties": False,
    },
    "annotations": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "openWorldHint": False,
    },
}


def command(tools, name, *args, data=None):
    return subprocess.run(
        [str(tools / name), *args],
        input=data,
        capture_output=True,
        timeout=25,
        check=True,
    ).stdout


def extract(path, ocr, tessdata, tools):
    suffix = path.suffix.lower()
    if (
        suffix
        in {
            ".txt",
            ".md",
            ".csv",
            ".tsv",
            ".json",
            ".xml",
            ".yaml",
            ".yml",
            ".py",
            ".ts",
        }
        and not ocr
    ):
        return path.read_text(encoding="utf-8")
    if suffix == ".docx" and not ocr:
        from docx import Document

        doc = Document(path)
        return "\n".join(
            [p.text for p in doc.paragraphs]
            + [
                " | ".join(c.text for c in row.cells)
                for table in doc.tables
                for row in table.rows
            ]
        )
    if suffix == ".xlsx" and not ocr:
        from openpyxl import load_workbook

        book = load_workbook(path, read_only=True, data_only=True, keep_links=False)
        try:
            return "\n".join(
                f"{sheet.title}!{cell.coordinate} {cell.value}"
                for sheet in book
                for row in sheet.iter_rows(min_row=1, max_row=12, max_col=8)
                for cell in row
                if cell.value is not None
            )
        finally:
            book.close()
    if suffix == ".pptx" and not ocr:
        from pptx import Presentation

        return "\n".join(
            f"Slide {i}: {shape.text}"
            for i, slide in enumerate(Presentation(path).slides, 1)
            for shape in slide.shapes
            if shape.has_text_frame
        )
    legacy = {".doc": "catdoc", ".xls": "xls2csv", ".ppt": "catppt"}
    if suffix in legacy and not ocr:
        return command(
            tools, legacy[suffix], "-s", "cp1252", "-d", "utf-8", str(path)
        ).decode()
    if suffix == ".pdf":
        if not ocr:
            return (
                "Page 1: "
                + command(
                    tools, "pdftotext", "-f", "1", "-l", "1", str(path), "-"
                ).decode()
            )
        raster = command(
            tools, "pdftoppm", "-f", "1", "-l", "1", "-r", "140", "-png", str(path)
        )
    elif suffix in {".png", ".jpg", ".webp"} and ocr:
        raster = path.read_bytes()
    else:
        raise ValueError("Unsupported fixture")

    return command(
        tools,
        "tesseract",
        "stdin",
        "stdout",
        "--tessdata-dir",
        tessdata,
        "-l",
        "eng+chi_sim",
        "--psm",
        "6",
        data=raster,
    ).decode()


def serve(manifest_path, audit_path, tessdata, tools_path):
    manifest = json.loads(Path(manifest_path).read_text())
    audit = Path(audit_path)

    def invoke(params):
        args = params.get("arguments", {})
        if params.get("name") != TOOL["name"] or not isinstance(args, dict):
            return {"isError": True, "content": [{"type": "text", "text": "Denied"}]}
        fid = args.get("attachment_id")
        ocr = args.get("ocr", False)
        valid = (
            isinstance(fid, str)
            and fid in manifest
            and type(ocr) is bool
            and not args.keys() - {"attachment_id", "ocr"}
        )
        outcome, payload = "denied", "附件不在本会话的授权清单内"
        if valid:
            path = Path(manifest[fid])
            try:
                if (
                    not path.is_file()
                    or path.is_symlink()
                    or path.stat().st_size > 1_000_000
                ):
                    raise ValueError
                with contextlib.redirect_stdout(sys.stderr):
                    payload = extract(path, ocr, tessdata, Path(tools_path))[:4000]
                outcome = "read" if payload.strip() else "empty"
            except Exception:  # noqa: BLE001 - only report a sanitized fixture failure
                outcome, payload = "error", "文档读取失败"
        with audit.open("a", encoding="utf-8") as stream:
            stream.write(
                json.dumps(
                    {
                        "id": fid
                        if valid or fid in ("earlier-forbidden", "sibling-forbidden")
                        else None,
                        "ocr": ocr is True,
                        "outcome": outcome,
                    }
                )
                + "\n"
            )
        return {
            "isError": outcome != "read",
            "content": [{"type": "text", "text": payload}],
        }

    for line in sys.stdin:
        msg = json.loads(line)
        if "id" not in msg:
            continue
        method = msg.get("method")
        if method == "initialize":
            result = {
                "protocolVersion": msg["params"]["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "curiotree-fixture-reader", "version": "1"},
            }
        elif method == "tools/list":
            result = {"tools": [TOOL]}
        elif method == "tools/call":
            result = invoke(msg["params"])
        elif method == "ping":
            result = {}
        else:
            print(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": msg["id"],
                        "error": {"code": -32601, "message": "Method not found"},
                    }
                ),
                flush=True,
            )
            continue
        print(
            json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}),
            flush=True,
        )


if __name__ == "__main__":
    os.umask(0o077)
    serve(*sys.argv[1:])
