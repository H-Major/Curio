"""Isolated read-only attachment parser subprocess.

Invoked once per read_attachment call in the platform's offline parser sandbox.
Receives a JSON spec on stdin and emits a single JSON response on stdout.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

MAX_OUTPUT_CHARS = 16_000
DEFAULT_LINE_WINDOW = 200
MAX_LINE_WINDOW = 400
MAX_PDF_PAGES_PER_CALL = 3
MAX_XLSX_ROWS = 120
MAX_XLSX_COLS = 20
MAX_IMAGE_PIXELS = 40_000_000
SUBPROCESS_TIMEOUT = 22

TEXT_EXTS = {
    "txt",
    "md",
    "json",
    "xml",
    "yaml",
    "yml",
    "csv",
    "tsv",
    "py",
    "ts",
}


def _truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def _run_tool(tool_path: str, args: list[str], *, stdin_bytes: bytes | None = None) -> bytes:
    proc = subprocess.run(
        [tool_path, *args],
        input=stdin_bytes,
        capture_output=True,
        timeout=SUBPROCESS_TIMEOUT,
        check=True,
    )
    return proc.stdout


def _read_text(path: Path, line_start: int | None, line_end: int | None) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    lines = raw.split("\n")
    total = len(lines)
    start = max(1, line_start or 1)
    if start > total:
        return {
            "ok": True,
            "text": f"(超出文件总行数：共 {total} 行，请求起始行 {start})",
            "meta": {"total_lines": total, "covered": f"{start}-", "truncated": False},
        }
    end_req = line_end if line_end is not None else min(total, start + DEFAULT_LINE_WINDOW - 1)
    end = min(total, max(start, min(end_req, start + MAX_LINE_WINDOW - 1)))
    numbered = "\n".join(f"{idx}: {lines[idx - 1]}" for idx in range(start, end + 1))
    body, char_trunc = _truncate(numbered)
    truncated = char_trunc or end < total
    return {
        "ok": True,
        "text": body,
        "meta": {
            "total_lines": total,
            "line_start": start,
            "line_end": end,
            "truncated": truncated,
            "ocr_used": False,
        },
    }


def _read_docx(path: Path, page: int | None, line_start: int | None, line_end: int | None) -> dict[str, Any]:
    from docx import Document

    doc = Document(str(path))
    blocks: list[str] = []
    for p in doc.paragraphs:
        if p.text.strip():
            blocks.append(p.text)
    for tbl in doc.tables:
        for row in tbl.rows:
            cells = [c.text.strip().replace("\n", " ") for c in row.cells]
            if any(cells):
                blocks.append(" | ".join(cells))
    total = len(blocks)
    if line_start is not None:
        start = max(1, line_start)
        end = min(total, line_end or (start + DEFAULT_LINE_WINDOW - 1))
    elif page is not None:
        per_page = 40
        start = (max(1, page) - 1) * per_page + 1
        end = min(total, start + per_page - 1)
    else:
        start = 1
        end = min(total, 120)
    selected = blocks[start - 1 : end]
    body, char_trunc = _truncate("\n".join(selected))
    return {
        "ok": True,
        "text": body or "(文档未提取到文本内容)",
        "meta": {
            "total_blocks": total,
            "covered": f"blocks {start}-{end}" if selected else "empty",
            "truncated": char_trunc or end < total,
            "ocr_used": False,
        },
    }


def _read_xlsx(path: Path, sheet: str | None, line_start: int | None, line_end: int | None) -> dict[str, Any]:
    from openpyxl import load_workbook

    with path.open("rb") as fh:
        wb = load_workbook(fh, read_only=True, data_only=True, keep_links=False)
        try:
            sheet_names = list(wb.sheetnames)
            if not sheet_names:
                return {"ok": True, "text": "(工作簿无工作表)", "meta": {"sheets": [], "truncated": False}}
            target = sheet if sheet in sheet_names else sheet_names[0]
            if sheet and sheet not in sheet_names:
                return {
                    "ok": False,
                    "error_code": "INVALID_ATTACHMENT_INPUT",
                    "message": f"工作表不存在，可用工作表：{', '.join(sheet_names[:20])}",
                }
            ws = wb[target]
            start_row = max(1, line_start or 1)
            end_row = min(
                start_row + MAX_XLSX_ROWS - 1,
                line_end if line_end is not None else start_row + MAX_XLSX_ROWS - 1,
            )
            rows_out: list[str] = [f"Sheets: {', '.join(sheet_names)}", f"Current Sheet: {target}"]
            row_count = 0
            has_more = False
            for r_idx, row in enumerate(
                ws.iter_rows(min_row=start_row, max_row=end_row + 1, max_col=MAX_XLSX_COLS, values_only=True),
                start=start_row,
            ):
                if r_idx > end_row:
                    has_more = True
                    break
                vals = ["" if v is None else str(v) for v in row]
                if any(vals):
                    rows_out.append(f"Row {r_idx}: " + " | ".join(vals).rstrip(" |"))
                    row_count += 1
            body, char_trunc = _truncate("\n".join(rows_out))
            return {
                "ok": True,
                "text": body,
                "meta": {
                    "sheet": target,
                    "sheets": sheet_names,
                    "rows_read": row_count,
                    "covered": f"{target} rows {start_row}-{end_row}",
                    "truncated": char_trunc or has_more,
                    "ocr_used": False,
                },
            }
        finally:
            wb.close()


def _read_pptx(path: Path, page: int | None) -> dict[str, Any]:
    from pptx import Presentation

    prs = Presentation(str(path))
    slides = list(prs.slides)
    total = len(slides)
    if page is not None:
        if page < 1 or page > total:
            return {
                "ok": True,
                "text": f"(超出幻灯片页数：共 {total} 页)",
                "meta": {"total_slides": total, "truncated": False},
            }
        indices = [page]
    else:
        indices = list(range(1, min(total, 15) + 1))

    parts: list[str] = []
    for idx in indices:
        slide = slides[idx - 1]
        texts = []
        for shape in slide.shapes:
            tf = getattr(shape, "text_frame", None)
            if getattr(shape, "has_text_frame", False) and tf is not None:
                t = tf.text.strip()
                if t:
                    texts.append(t)
        parts.append(f"[Slide {idx}/{total}]\n" + ("\n".join(texts) or "(无文本)"))
    body, char_trunc = _truncate("\n\n".join(parts))
    return {
        "ok": True,
        "text": body,
        "meta": {
            "total_slides": total,
            "covered": f"slides {indices[0]}-{indices[-1]}" if indices else "empty",
            "truncated": char_trunc or (indices and indices[-1] < total),
            "ocr_used": False,
        },
    }


def _read_legacy_office(path: Path, ext: str, tools: dict[str, str | None]) -> dict[str, Any]:
    tool_key = {"doc": "catdoc", "xls": "xls2csv", "ppt": "catppt"}[ext]
    tool_path = tools.get(tool_key)
    if not tool_path:
        return {
            "ok": False,
            "error_code": "FILE_READER_UNAVAILABLE",
            "message": f"旧版 Office 读取工具 ({tool_key}) 不可用",
        }
    out = _run_tool(tool_path, ["-s", "cp1252", "-d", "utf-8", str(path)])
    text = out.decode("utf-8", errors="replace").strip()
    body, char_trunc = _truncate(text)
    return {
        "ok": True,
        "text": body or "(未提取到文本)",
        "meta": {"truncated": char_trunc, "ocr_used": False},
    }


def _pdf_page_count(path: Path, pdfinfo: str | None) -> int | None:
    if not pdfinfo:
        return None
    try:
        out = _run_tool(pdfinfo, [str(path)]).decode("utf-8", errors="replace")
        m = re.search(r"^Pages:\s*(\d+)", out, re.MULTILINE)
        return int(m.group(1)) if m else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _run_tesseract(image_bytes: bytes, tesseract: str, tessdata_dir: str) -> str:
    langs = "eng+chi_sim" if (Path(tessdata_dir) / "chi_sim.traineddata").is_file() else "eng"
    out = _run_tool(
        tesseract,
        ["stdin", "stdout", "--tessdata-dir", tessdata_dir, "-l", langs, "--psm", "6"],
        stdin_bytes=image_bytes,
    )
    return out.decode("utf-8", errors="replace").strip()


def _read_pdf(
    path: Path,
    page: int | None,
    ocr: bool,
    tools: dict[str, str | None],
    tessdata_dir: str | None,
) -> dict[str, Any]:
    total_pages = _pdf_page_count(path, tools.get("pdfinfo"))
    start_p = max(1, page or 1)
    # With no page count, probing past EOF would discard the pages already
    # read. Return one page and mark the coverage as partial.
    if page is not None or total_pages is None:
        end_p = start_p
    else:
        end_p = min(total_pages, start_p + MAX_PDF_PAGES_PER_CALL - 1)
    if total_pages is not None and start_p > total_pages:
        return {
            "ok": True,
            "text": f"(超出 PDF 总页数：共 {total_pages} 页)",
            "meta": {"total_pages": total_pages, "truncated": False, "ocr_used": False},
        }

    if not ocr:
        pdftotext = tools.get("pdftotext")
        if not pdftotext:
            return {
                "ok": False,
                "error_code": "FILE_READER_UNAVAILABLE",
                "message": "PDF 文本读取工具不可用",
            }
        parts: list[str] = []
        for p in range(start_p, end_p + 1):
            raw = _run_tool(pdftotext, ["-f", str(p), "-l", str(p), str(path), "-"]).decode(
                "utf-8", errors="replace"
            ).strip()
            parts.append(f"[Page {p}]\n{raw or '(本页无可选文字层，如需扫描识别请传入 ocr=true)'}")
        body, char_trunc = _truncate("\n\n".join(parts))
        return {
            "ok": True,
            "text": body,
            "meta": {
                "total_pages": total_pages,
                "covered": f"pages {start_p}-{end_p}",
                "truncated": char_trunc or total_pages is None or end_p < total_pages,
                "ocr_used": False,
            },
        }

    pdftoppm = tools.get("pdftoppm")
    tesseract = tools.get("tesseract")
    if not pdftoppm or not tesseract or not tessdata_dir:
        return {
            "ok": False,
            "error_code": "FILE_READER_UNAVAILABLE",
            "message": "PDF 扫描 OCR 工具不可用",
        }
    parts = []
    for p in range(start_p, min(end_p, start_p + 1) + 1):
        png_bytes = _run_tool(pdftoppm, ["-f", str(p), "-l", str(p), "-r", "140", "-png", str(path)])
        text = _run_tesseract(png_bytes, tesseract, tessdata_dir)
        parts.append(f"[Page {p} (OCR)]\n{text or '(OCR 未识别出文字)'}")
    body, char_trunc = _truncate("\n\n".join(parts))
    return {
        "ok": True,
        "text": body,
        "meta": {
            "total_pages": total_pages,
            "covered": f"pages {start_p}-{min(end_p, start_p + 1)} (OCR)",
            "truncated": char_trunc
            or total_pages is None
            or min(end_p, start_p + 1) < total_pages,
            "ocr_used": True,
        },
    }


def _read_image_ocr(
    path: Path,
    ocr: bool,
    tools: dict[str, str | None],
    tessdata_dir: str | None,
) -> dict[str, Any]:
    if not ocr:
        return {
            "ok": False,
            "error_code": "INVALID_ATTACHMENT_INPUT",
            "message": "图片若需读取其中文字，请传入 ocr=true。",
        }
    tesseract = tools.get("tesseract")
    if not tesseract or not tessdata_dir:
        return {
            "ok": False,
            "error_code": "FILE_READER_UNAVAILABLE",
            "message": "本地 OCR 工具不可用",
        }
    from io import BytesIO

    from PIL import Image

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    with Image.open(path) as img:
        buf = BytesIO()
        img.convert("RGB").save(buf, format="PNG")
        png_bytes = buf.getvalue()
    text = _run_tesseract(png_bytes, tesseract, tessdata_dir)
    body, char_trunc = _truncate(text)
    return {
        "ok": True,
        "text": body or "(OCR 未识别出文字)",
        "meta": {"truncated": char_trunc, "ocr_used": True},
    }


def dispatch(spec: dict[str, Any]) -> dict[str, Any]:
    path = Path(spec["path"])
    ext = str(spec["extension"]).lower()
    page = spec.get("page")
    sheet = spec.get("sheet")
    line_start = spec.get("line_start")
    line_end = spec.get("line_end")
    ocr = bool(spec.get("ocr", False))
    tools = spec.get("tools") or {}
    tessdata_dir = spec.get("tessdata_dir")

    if not path.is_file() or path.is_symlink():
        return {"ok": False, "error_code": "ATTACHMENT_MISSING", "message": "附件原件不可访问"}

    if ext in TEXT_EXTS:
        return _read_text(path, line_start, line_end)
    if ext == "docx":
        return _read_docx(path, page, line_start, line_end)
    if ext == "xlsx":
        return _read_xlsx(path, sheet, line_start, line_end)
    if ext == "pptx":
        return _read_pptx(path, page)
    if ext in ("doc", "xls", "ppt"):
        return _read_legacy_office(path, ext, tools)
    if ext == "pdf":
        return _read_pdf(path, page, ocr, tools, tessdata_dir)
    if ext in ("png", "jpg", "jpeg", "webp"):
        return _read_image_ocr(path, ocr, tools, tessdata_dir)
    return {"ok": False, "error_code": "UNSUPPORTED_FILE_TYPE", "message": "不支持读取该格式"}


def main() -> None:
    os.umask(0o077)
    try:
        spec = json.loads(sys.stdin.read())
        result = dispatch(spec)
    except subprocess.TimeoutExpired:
        result = {"ok": False, "error_code": "FILE_READER_UNAVAILABLE", "message": "文档解析超时，请缩小页码或行区间后重试"}
    except Exception:  # noqa: BLE001 - sanitize all parser failures at subprocess boundary
        result = {"ok": False, "error_code": "INVALID_FILE", "message": "文件解析失败或内容损坏"}
    sys.stdout.write(json.dumps(result, ensure_ascii=False))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
