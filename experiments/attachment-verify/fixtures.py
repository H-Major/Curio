"""Synthetic documents with independent markers absent from prompts and filenames."""

import secrets
import zlib
from pathlib import Path

from docx import Document
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.util import Inches


def write_text_pdf(path, marker, *, compressed=False):
    content = f"BT /F1 24 Tf 50 700 Td (Verification: {marker}) Tj ET".encode()
    filter_spec = b" /Filter /FlateDecode" if compressed else b""
    if compressed:
        content = zlib.compress(content)
    objects = [
        b"<</Type/Catalog /Pages 2 0 R>>",
        b"<</Type/Pages /Kids [3 0 R] /Count 1>>",
        b"<</Type/Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources <</Font <</F1 4 0 R>>>> /Contents 5 0 R>>",
        b"<</Type/Font /Subtype/Type1 /BaseFont/Helvetica>>",
        f"<</Length {len(content)}".encode()
        + filter_spec
        + b">>\nstream\n"
        + content
        + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{n} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(f"trailer <</Size 6 /Root 1 0 R>>\nstartxref\n{xref}\n%%EOF\n".encode())
    path.write_bytes(pdf)


def build(folder: Path, font_path: Path, chinese_font: Path | None = None):
    markers = {}
    paths = {}

    def sample(key, name):
        mark = secrets.token_hex(5).upper()
        markers[key] = mark
        paths[key] = folder / name
        return paths[key], mark

    for extension, body in {
        "txt": "verification = {}\n",
        "md": "# Synthetic specimen\n\nVerification = {}\n",
        "json": '{{"verification":"{}"}}\n',
        "xml": "<fixture><verification>{}</verification></fixture>\n",
        "yaml": "verification: {}\n",
        "yml": "verification: {}\n",
        "csv": "property,value\nverification,{}\n",
        "tsv": "property\tvalue\nverification\t{}\n",
        "py": 'verification = "{}"\n',
        "ts": 'const verification = "{}";\n',
    }.items():
        file, mark = sample(extension, f"specimen.{extension}")
        file.write_text(body.format(mark), encoding="utf-8")

    file, mark = sample("pdf-text", "paper.pdf")
    write_text_pdf(file, mark)

    file, mark = sample("pdf-compressed", "compressed.pdf")
    write_text_pdf(file, mark, compressed=True)

    file, mark = sample("docx", "paper.docx")
    doc = Document()
    doc.add_heading("Synthetic specimen")
    doc.add_paragraph(f"Verification: {mark}")
    doc.save(file)

    file, mark = sample("xlsx", "table.xlsx")
    book = Workbook()
    book.active.title = "Evidence"
    book.active.append(["Verification", mark])
    book.save(file)

    file, mark = sample("pptx", "slides.pptx")
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.shapes.add_textbox(
        Inches(1), Inches(1), Inches(7), Inches(1)
    ).text = f"Verification: {mark}"
    deck.save(file)

    font = ImageFont.truetype(str(font_path), 47)
    for key, name in (
        ("png", "picture.png"),
        ("jpg", "picture.jpg"),
        ("jpeg", "picture.jpeg"),
        ("webp", "picture.webp"),
        ("pdf-scan", "scan.pdf"),
    ):
        file, mark = sample(key, name)
        picture = Image.new("RGB", (1100, 200), "white")
        ImageDraw.Draw(picture).text(
            (40, 60), f"Verification: {mark}", font=font, fill="black"
        )
        if key == "pdf-scan":
            picture.save(file, "PDF")
        else:
            picture.save(file)

    if chinese_font:
        file, mark = sample("ocr-cn", "chinese.png")
        picture = Image.new("RGB", (1100, 200), "white")
        chinese = ImageFont.truetype(str(chinese_font), 47)
        ImageDraw.Draw(picture).text(
            (40, 60), f"松树试验 {mark}", font=chinese, fill="black"
        )
        picture.save(file)

    for key in ("earlier-forbidden", "sibling-forbidden"):
        file, mark = sample(key, f"{key}.txt")
        file.write_text(mark, encoding="utf-8")
    return paths, markers


LEGACY_LABELS = {
    "doc": "simple file",
    "xls": "replaceMe",
    "ppt": "This is a test title",
}


def build_legacy(paths, markers, folder, templates):
    # Same-width replacements in public, ordinary format fixtures preserve
    # stream offsets while giving the model fresh values it cannot guess.
    alphabet = "ACFHJKMNPRTUVWXY234679"
    for extension, label in LEGACY_LABELS.items():
        data = (templates / f"template.{extension}").read_bytes()
        replacements = 0
        marker = "".join(secrets.choice(alphabet) for _ in label)
        for encoding in ("ascii", "utf-16-le"):
            old = label.encode(encoding)
            replacements += data.count(old)
            data = data.replace(old, marker.encode(encoding))
        if not replacements:
            raise ValueError(
                f"Legacy fixture does not match expected template: {extension}"
            )
        path = folder / f"legacy.{extension}"
        path.write_bytes(data)
        paths[extension], markers[extension] = path, marker
