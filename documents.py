"""Translate page regions in place while preserving the original page geometry."""
from collections import defaultdict
import csv
from dataclasses import dataclass, field
from html import escape
import io
import math
from pathlib import Path
import re
import shutil
import statistics
import subprocess

import pymupdf as pdf

ALPHA = re.compile(r"[A-Za-z]")
ADDRESS = re.compile(r"(?:https?://|www\.)\S+|\S+@\S+\.\S+", re.I)


@dataclass
class Line:
    text: str
    box: pdf.Rect
    size: float
    color: int = 0
    angle: int = 0
    bold: bool = False
    # Pixels behind scanned words are covered individually to retain nearby artwork.
    patches: list = field(default_factory=list)


def needs_translation(text):
    return bool(ALPHA.search(text)) and not ADDRESS.fullmatch(text.strip())


def native_groups(page):
    groups = []
    flags = pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES
    for block in page.get_text("dict", flags=flags)["blocks"]:
        rows = []
        for line in block.get("lines", []):
            direction = line["dir"]
            angle = int(round(math.degrees(math.atan2(-direction[1], direction[0])) / 90) * 90) % 360
            pieces = []
            for span in line["spans"]:
                if not span["text"].strip():
                    if pieces:
                        pieces[-1][-1] = {**pieces[-1][-1], "text": pieces[-1][-1]["text"] + span["text"]}
                    continue
                # Scanned PDFs often carry a hidden OCR layer. Use visible image coordinates below.
                if (span.get("alpha", 255) == 0 or "glyphless" in span["font"].lower()) and page.get_image_info():
                    continue
                if not pieces or (angle == 0 and span["bbox"][0] - pieces[-1][-1]["bbox"][2] > max(4, span["size"] * .75)):
                    pieces.append([])
                pieces[-1].append(span)
            for spans in pieces:
                text = "".join(s["text"] for s in spans).strip()
                bounds = pdf.Rect(spans[0]["bbox"])
                for s in spans[1:]:
                    bounds |= pdf.Rect(s["bbox"])
                bounds &= page.rect
                if not text or bounds.is_empty:
                    continue
                style = max(spans, key=lambda s: len(s["text"].strip()))
                new = Line(text, bounds, style["size"], style["color"], angle, bool(style["flags"] & 16))
                # A row of table cells or a column jump must start a separate region.
                if rows:
                    old = rows[-1][-1]
                    continuation = (angle == old.angle == 0 and
                                    new.box.y0 >= old.box.y0 + old.box.height * .48 and
                                    new.box.y0 < old.box.y1 + old.size * .85 and
                                    abs(new.box.x0 - rows[-1][0].box.x0) < old.size * 1.8 and
                                    abs(new.size - old.size) < old.size * .16 and new.bold == old.bold and
                                    new.color == old.color)
                    if continuation:
                        rows[-1].append(new)
                        continue
                rows.append([new])
        groups.extend(rows)
    return groups


def render(page, target, width=1560):
    scale = min(width / page.rect.width, 2400 / page.rect.height, 4)
    page.get_pixmap(matrix=pdf.Matrix(scale, scale), alpha=False).save(str(target))


def scan_groups(page, known):
    if not shutil.which("tesseract"):
        raise ValueError("画像の英文を読み取るには英語のTesseract OCRが必要です。")
    scale = min(3.1, 4100 / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pdf.Matrix(scale, scale), colorspace=pdf.csRGB, alpha=False)
    command = ["tesseract", "stdin", "stdout", "-l", "eng", "--psm",
               "11" if known else "3", "-c", "thresholding_method=2", "tsv"]
    result = subprocess.run(command, input=pix.tobytes("png"), capture_output=True, timeout=180)
    if result.returncode:
        raise ValueError("画像の英語OCRに失敗しました。Tesseractのengデータを確認してください。")
    rows = defaultdict(list)
    for word in csv.DictReader(io.StringIO(result.stdout.decode()), delimiter="\t", quoting=csv.QUOTE_NONE):
        text = (word.get("text") or "").strip()
        if word["level"] != "5" or not text:
            continue
        x, y, w, h = (int(word[k]) for k in ("left", "top", "width", "height"))
        box = pdf.Rect(x / scale, y / scale, (x + w) / scale, (y + h) / scale)
        center = (box.tl + box.br) * .5
        if any(center in rect for rect in known):
            continue
        # A median of nearby pixels also handles light lettering on dark diagrams.
        samples = [pix.pixel(max(0, min(pix.width - 1, xx)), max(0, min(pix.height - 1, yy)))
                   for xx in (x, x+w//2, x+w) for yy in (y-2, y+h+1)]
        bg = tuple(statistics.median(v) / 255 for v in zip(*samples))
        key = tuple(word[k] for k in ("block_num", "par_num", "line_num"))
        rows[key].append((text, box, bg))
    groups = []
    last_par = None
    for key, words in rows.items():
        cells = []
        for word in words:
            box = word[1]
            if not cells or box.x0 - cells[-1][-1][1].x1 > max(6, box.height * 1.6):
                cells.append([])
            cells[-1].append(word)
        for cell in cells:
            bounds = pdf.Rect(cell[0][1])
            for _, box, _ in cell:
                bounds |= box
            color = 0xffffff if sum(cell[0][2]) < 1.35 else 0x182635
            line = Line(" ".join(word for word, _, _ in cell), bounds, bounds.height, color,
                        patches=[(box, bg) for _, box, bg in cell])
            if (len(cells) == 1 and groups and key[:2] == last_par and
                    abs(line.box.x0 - groups[-1][0].box.x0) < line.size * 1.8 and
                    line.box.y0 >= groups[-1][-1].box.y1 - 2):
                groups[-1].append(line)
            else:
                groups.append([line])
        last_par = key[:2]
    return groups


def translated_page(page, translate, progress):
    # PyMuPDF extraction uses unrotated coordinates. Normalize before OCR and editing.
    if page.rotation:
        page.remove_rotation()
    groups = native_groups(page)
    images = page.get_image_info()
    # Outlined figure labels may coexist with selectable body text on the same page.
    artwork = bool(images) or any(kind.endswith("-path") for kind, _ in page.get_bboxlog())
    if artwork or not groups:
        groups.extend(scan_groups(page, [row.box for g in groups for row in g]))
    regions = []
    for group in groups:
        text = re.sub(r"(?<=\w)-\s+(?=[a-z])", "", " ".join(row.text for row in group))
        if needs_translation(text):
            regions.append((group, text))
    replacements = []
    for i, (group, text) in enumerate(regions):
        progress(i, len(regions))
        result = translate(text)
        if result.strip() and result.strip() != text.strip():
            replacements.append((group, result))
    for group, _ in replacements:
        for row in group:
            # Remove native glyphs using an interior rectangle to avoid touching adjacent lines.
            rect = pdf.Rect(row.box)
            if row.angle in (0, 180):
                rect.y0 += rect.height * .26
                rect.y1 -= rect.height * .2
            else:
                rect.x0 += rect.width * .2
                rect.x1 -= rect.width * .2
            page.add_redact_annot(rect, fill=False, cross_out=False)
    if replacements:
        page.apply_redactions(images=0, graphics=0)
    for group, result in replacements:
        frame = pdf.Rect(group[0].box)
        for row in group:
            frame |= row.box
            for box, bg in row.patches:
                page.draw_rect(box + (-.35, -.35, .35, .35), color=None, fill=bg, overlay=True)
        style = group[0]
        css = (f"* {{margin:0; padding:0}} div {{font-family:sans-serif; "
               f"font-size:{style.size:.2f}pt; line-height:1.12; color:#{style.color:06x}; "
               f"font-weight:{'bold' if style.bold else 'normal'};}}")
        spare, _ = page.insert_htmlbox(frame, '<div lang="ja">' + escape(result) + "</div>",
                                       css=css, rotate=style.angle, scale_low=0)
        if spare < 0:
            raise ValueError("訳文を元のページの枠に配置できませんでした。")
    return bool(images and not regions and not groups)


def process_document(directory: Path, translate, update, check):
    try:
        doc = pdf.open(directory / "original.pdf")
    except Exception as exc:
        raise ValueError("このファイルをPDFとして開けませんでした。") from exc
    with doc:
        if not doc.is_pdf or not len(doc):
            raise ValueError("ページのあるPDFを選択してください。")
        if doc.needs_pass:
            raise ValueError("パスワードで保護されています。ロックを解除したPDFを選択してください。")
        total = len(doc)
        update(total=total, phase="preview")
        for index, page in enumerate(doc, 1):
            check()
            render(page, directory / f"source-{index}.png")
            update(originals=index)
        cache = {}
        unread_pages = []
        def cached(text):
            check()
            if text not in cache:
                cache[text] = translate(text)
            return cache[text]
        for index, page in enumerate(doc, 1):
            check()
            update(phase="reading", current=index, region=0, regions=0)
            def progress(done, count):
                check()
                update(phase="translating", region=done, regions=count)
            if translated_page(page, cached, progress):
                unread_pages.append(index)
                update(unread_pages=list(unread_pages))
            render(page, directory / f"result-{index}.png")
            update(completed=index)
        check()
        update(phase="saving")
        doc.subset_fonts()
        doc.ez_save(directory / "translated.pdf", garbage=4)
