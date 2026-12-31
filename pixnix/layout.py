"""Read-only PDF overlays. The caller holds files.parser_lock for both entry points."""

import re
from collections import Counter, defaultdict
from itertools import groupby

import pymupdf

from .extract import _columns, _join_wrapped, _pdf_lines


def _key(text):
    # _join_wrapped removes some line-end hyphens and inserts spaces.
    return "".join(text.replace("-", "").replace("\xad", "").split()) or text


def _map_blocks(lines, width, blocks):
    """Replay extraction order and match whole runs of lines, including duplicates."""
    source = [line for col in _columns(lines, width) for line in col]
    offsets = {0: 0}
    chunks = []
    end = 0
    for line in source:
        chunks.append(_key(line.text))
        end += len(chunks[-1])
        offsets[end] = len(chunks)
    text = "".join(chunks)
    mapped = {}
    cursor = 0
    for block in blocks:
        key = _key(block.get("en", ""))
        if not key or block.get("kind") == "page":
            continue
        start = text.find(key, cursor)
        while start >= 0:
            end = start + len(key)
            if start in offsets and end in offsets:
                mapped[block["id"]] = source[offsets[start] : offsets[end]]
                cursor = end
                break
            start = text.find(key, start + 1)
    return mapped


def _gutter(lines, width):
    # Require substantial lines on *both* sides. Repeated starts inside a
    # centered equation or a page of single-column prose are insufficient.
    body = [
        line
        for line in lines
        if line.right - line.x > width * 0.14 and len(line.text) >= 12
    ]
    starts = Counter(
        round(line.x / 5) * 5 for line in body if 0.42 * width < line.x < 0.71 * width
    )
    for x, count in starts.most_common():
        if count < 2:
            break
        left = [line for line in body if line.right < x - 6 and line.x < 0.35 * width]
        right = [line for line in body if abs(line.x - x) < 5]
        if len(left) >= 2 and left[0].y < right[-1].y and right[0].y < left[-1].y:
            return (max(line.right for line in left) + x) / 2
    return None


def _reading_order(ids, mapped, gutter):
    if gutter is None:
        return ids
    # Spanning and unmapped blocks are boundaries. Stable partition preserves
    # fragments at the same baseline and never splits a stored paragraph.
    side = {}
    for key, lines in mapped.items():
        if all(line.right <= gutter for line in lines):
            side[key] = 0
        elif all(line.x >= gutter for line in lines):
            side[key] = 1
    order = []
    for can_sort, group in groupby(ids, key=side.__contains__):
        band = list(group)
        if can_sort:
            left = [line.y for k in band if not side[k] for line in mapped[k]]
            right = [line.y for k in band if side[k] for line in mapped[k]]
            if left and right and max(left) >= min(right) and max(right) >= min(left):
                band.sort(key=side.get)
        order.extend(band)
    return order


def _region(page, rect):
    """Unrotated CropBox points to rotated MediaBox fractions (top-left origin)."""
    media, crop = page.mediabox, page.cropbox
    x, y = crop.x0 - media.x0, crop.y0
    x0, y0, x1, y1 = rect + (x, y, x, y)
    x0, x1 = x0 / media.width, x1 / media.width
    y0, y1 = y0 / media.height, y1 / media.height
    for _ in range(page.rotation // 90):
        x0, y0, x1, y1 = 1 - y1, x0, 1 - y0, x1
    return [max(0, min(1, v)) for v in (x0, y0, x1, y1)]


_CAPTION = re.compile(r"^(?:fig(?:ure)?\.?|图)\s*S?\d+(?:[.:：|—\s]|$)", re.IGNORECASE)


def _figures(page, mapped, lines, gutter):
    captions = [
        (k, line)
        for k, group in mapped.items()
        for line in group
        if _CAPTION.match(line.text)
        and not re.match(
            r"^fig(?:ure)?\.?\s*S?\d+\s+(?:shows?|illustrates?|is|depicts?|presents?)\b",
            line.text,
            re.IGNORECASE,
        )
    ]
    if not captions:
        return
    width, height = page.cropbox.width, page.cropbox.height
    # The display list includes inline rasters and individual vector strokes.
    # No image decoding or potentially huge lists of Bézier vertices needed.
    marks = [
        (kind, pymupdf.Rect(bbox))
        for kind, bbox in page.get_bboxlog()
        if kind in {"fill-image", "fill-path", "stroke-path", "fill-shade"}
    ]
    if (
        gutter is None
        and any(c.right < width / 2 for _, c in captions)
        and any(c.x > width / 2 for _, c in captions)
    ):
        gutter = width / 2
    for key, caption in captions:
        x0, x1 = 0, width
        if gutter and caption.right <= gutter:
            x1 = gutter
        elif gutter and caption.x >= gutter:
            x0 = gutter
        # Keep only the band above this caption up to the last prose line.
        bottom = caption.y - 0.6 * caption.size
        top = max(
            (
                line.y + 0.25 * line.size
                for line in lines
                if line.y < bottom
                and x0 <= line.x < x1
                and (len(line.text) >= 32 or _CAPTION.match(line.text))
            ),
            default=0,
        )
        area = pymupdf.Rect()
        raster = pymupdf.Rect()
        for kind, mark in marks:
            if mark.y1 < 0.09 * height and mark.height < 0.055 * height:
                continue
            if mark.y0 < top - 2 or mark.y1 > bottom + 2 or mark.height > height * 0.85:
                continue
            if mark.x1 <= x0 or mark.x0 >= x1 or max(mark.width, mark.height) < 2:
                continue
            area |= mark
            if kind == "fill-image" and mark.width >= 36 and mark.height >= 24:
                raster |= mark
        if not raster.is_empty and bottom - raster.y1 <= 42:
            area = raster
        if (
            area.width < 36
            or area.height < 24
            or bottom - area.y1 > 42
            or area.x0 > caption.right + 0.3 * (x1 - x0)
            or area.x1 < caption.x - 12
        ):
            continue
        # Vector labels are separate PDF text objects, sometimes slightly
        # outside the drawing. Include only complete, short runs in this band.
        labels = []
        bounds = pymupdf.Rect(area)
        for bid, group in mapped.items():
            text = " ".join(line.text for line in group)
            if (
                bid == key
                or len(text) > 60
                or not re.match(
                    r"^(?:\([a-z]\)|step\s*\d+\b|[a-z]\s*=\s*\d(?:\s+\d){2})",
                    text,
                    re.IGNORECASE,
                )
            ):
                continue
            if not all(
                area.x0 - 18 <= line.x < line.right <= area.x1 + 18
                and max(top, area.y0 - 12) <= line.y < min(bottom, area.y1 + 23)
                for line in group
            ):
                continue
            labels.append(bid)
            for line in group:
                bounds |= pymupdf.Rect(
                    line.x, line.y - line.size, line.right, line.y + 0.3 * line.size
                )
        yield {
            "block": key,
            "page": page.number + 1,
            "region": _region(page, bounds + (-3, -3, 3, 3)),
            "labels": labels,
        }


_TAG = re.compile(r"[（(]\s*([A-Za-z]?\d{1,3}(?:\.\d+)?[a-z]?)\s*[)）]$")
_RELATION = re.compile(r"[=≈≡≤≥∝≠→∫∑]")


def _math_fragment(text):
    """Stop at prose even when the extractor joined it to a formula."""
    if (
        text.endswith((":", "："))
        or _CAPTION.match(text)
        or re.search(r"[\u3400-\u9fff]{2}", text)
    ):
        return False
    # Mixed-case variable names, Greek symbols and function calls often
    # occur in separate spans (e.g. dIbias, sin2, sinc). Count prose words.
    if text in {"and", "or"}:
        return True
    if re.match(
        r"^(?:where|with|when|then|for|thus|and|or|from|here)\b", text, re.IGNORECASE
    ):
        return False
    if _RELATION.search(text) and re.search(r"\b(?:exp|log|sin|cos|cov)\b", text):
        text = re.sub(r"\b(?:exp|log|sin|cos|cov)\b", "", text)
    words = re.findall(r"\b[a-z]{3,}\b(?!\()", text)
    return len(words) <= 1 and (
        not words or len(words[0]) <= 5 or bool(_RELATION.search(text))
    )


def _equation_band(column, tag):
    """Grow from an equation number through nearby stacked symbols and fractions."""
    i = column.index(tag)
    lo = hi = i
    size = max(tag.size, 5)
    while lo > 0:
        line = column[lo - 1]
        if (
            tag.y - line.y > 12 * size
            or column[lo].y - line.y > 2.2 * size
            or _TAG.fullmatch(line.text)
            or not _math_fragment(line.text)
        ):
            break
        lo -= 1
    while hi + 1 < len(column):
        line = column[hi + 1]
        if (
            line.y - tag.y > 5 * size
            or line.y - column[hi].y > 1.65 * size
            or _TAG.fullmatch(line.text)
            or not _math_fragment(line.text)
        ):
            break
        hi += 1
    return lo, hi


def _column_bounds(line, width, gutter):
    if gutter is None:
        return 0, width
    return (0, gutter) if line.x < gutter else (gutter, width)


def _equation_text(mapped, ids, band):
    # Never replace the prose around a formula. A mixed block may contain
    # several displays; keep only the contiguous source runs for this one.
    members = {id(line) for line in band}
    parts = []
    for key in ids:
        for inside, run in groupby(mapped.get(key, []), lambda l: id(l) in members):
            if inside:
                parts.append({"block": key, "text": _join_wrapped(list(run))})
    return {
        "parts": parts,
        "symbols": [
            [round(line.x, 1), round(line.y, 1), line.size, line.text] for line in band
        ],
    }


def _equations(page, mapped, ids, gutter):
    # _Line instances can have identical contents in different parts of a
    # fraction. Track identity to avoid hiding either copy's surrounding text.
    owners = {id(line): key for key in ids for line in mapped.get(key, [])}
    lines = sorted(
        (line for group in mapped.values() for line in group), key=lambda l: (l.y, l.x)
    )
    used = set()
    placements = []
    width = page.cropbox.width
    for tag in lines:
        match = _TAG.search(tag.text)
        if not match or not (
            _TAG.fullmatch(tag.text)
            or (_RELATION.search(tag.text) and _math_fragment(tag.text))
        ):
            continue
        left, right = _column_bounds(tag, width, gutter)
        if tag.right < left + (right - left) * 0.55:
            continue
        column = [line for line in lines if line.x >= left and line.right <= right]
        if tag not in column:
            continue
        lo, hi = _equation_band(column, tag)
        band = column[lo : hi + 1]
        if not any(_RELATION.search(line.text) for line in band):
            continue
        members = {id(line) for line in band}
        if members & used:
            continue
        used.update(members)
        # A mixed block may anchor a preview, but its prose must stay visible.
        keys = {owners[marker] for marker in members}
        safe = [
            k
            for k in ids
            if k in keys and all(id(line) in members for line in mapped[k])
        ]
        anchor = next(k for k in ids if k in keys)
        size = max(line.size for line in band)
        # Some publishers draw the first Greek letter as a vector outline.
        x0 = max(left, min(line.x for line in band) - 2.35 * size)
        top = band[0].y - 1.65 * size
        bottom = band[-1].y + size
        if lo:
            previous = column[lo - 1]
            if previous.right >= x0:
                top = max(band[0].y - 1.35 * size, previous.y + previous.size * 0.35)
        if hi + 1 < len(column):
            following = column[hi + 1]
            bottom = min(bottom, following.y - following.size)
        area = pymupdf.Rect(x0, top, max(line.right for line in band) + 5, bottom)
        if not area.is_empty:
            placements.append(
                {
                    "block": anchor,
                    "blocks": safe,
                    "page": page.number + 1,
                    "region": _region(page, area),
                    "number": match[1],
                    **_equation_text(mapped, ids, band),
                }
            )

    # Unnumbered displays require a standalone indented formula with whitespace
    # above and below. Do not turn inline equalities in paragraphs into previews.
    for key, group in mapped.items():
        if len(group) != 1:
            continue
        line = group[0]
        if (
            id(line) in used
            or "=" not in line.text
            or not _math_fragment(line.text)
            or _TAG.search(line.text)
            or line.size <= 0
        ):
            continue
        left, right = _column_bounds(line, width, gutter)
        if (
            line.x < left + 0.18 * (right - left)
            or line.right > right - 0.12 * (right - left)
            or any(
                other is not line
                and left <= other.x < right
                and abs(other.y - line.y) < 1.5 * line.size
                for other in lines
            )
        ):
            continue
        area = pymupdf.Rect(
            line.x - 5,
            line.y - 1.35 * line.size,
            line.right + 5,
            line.y + 0.6 * line.size,
        )
        placements.append(
            {
                "block": key,
                "blocks": [key],
                "page": page.number + 1,
                "region": _region(page, area),
                "number": "",
                **_equation_text(mapped, [key], group),
            }
        )
    rank = {k: i for i, k in enumerate(ids)}
    return sorted(placements, key=lambda eq: rank[eq["block"]])


def analyze(raw: bytes, blocks: list[dict]) -> dict:
    """Return a reading order and placements keyed only by existing block IDs."""
    result = {"order": [b["id"] for b in blocks], "figures": [], "equations": []}
    pages = defaultdict(list)
    for index, block in enumerate(blocks):
        if block.get("page"):
            pages[block["page"]].append(index)
    if not pages:
        return result
    with pymupdf.open(stream=raw, filetype="pdf") as pdf:
        # Match the repeated-margin removal in extract._pdf before alignment.
        raw_lines = {}
        margins = Counter()
        for n in pages:
            if 1 <= n <= len(pdf):
                raw_lines[n] = _pdf_lines(pdf[n - 1])
                margins.update({line.margin for line in raw_lines[n] if line.margin})
        for n, source in raw_lines.items():
            page = pdf[n - 1]
            width = page.cropbox.width
            lines = [line for line in source if margins[line.margin] < 2] or source
            part = [blocks[i] for i in pages[n]]
            mapped = _map_blocks(lines, width, part)
            # Use the same rotated page coordinates as the original-page viewer.
            # Leave unmatched blocks without a target rather than guessing.
            anchors = result.setdefault("anchors", {})
            for key, group in mapped.items():
                rect = pymupdf.Rect(
                    min(line.x for line in group),
                    min(line.y - line.size for line in group),
                    max(line.right for line in group),
                    max(line.y + 0.3 * line.size for line in group),
                )
                anchors[key] = _region(page, rect)
            gutter = _gutter(lines, width)
            result["figures"].extend(_figures(page, mapped, lines, gutter))
            ids = _reading_order([b["id"] for b in part], mapped, gutter)
            result["equations"].extend(_equations(page, mapped, ids, gutter))
            for index, key in zip(pages[n], ids):
                result["order"][index] = key
    return result


def render_crop(raw: bytes, page: int, region: list) -> bytes:
    """Render a bounded PNG clip in the same rotated MediaBox as pdftoppm."""
    x0, y0, x1, y1 = region
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise ValueError("无效的裁剪区域")
    with pymupdf.open(stream=raw, filetype="pdf") as pdf:
        if not 1 <= page <= len(pdf):
            raise ValueError("无效的页码")
        target = pdf[page - 1]
        media = target.mediabox
        # Only the temporary in-memory document changes. PDF CropBox y
        # coordinates in PyMuPDF are relative to the top of the MediaBox.
        target.set_cropbox(pymupdf.Rect(media.x0, 0, media.x1, media.height))
        w, h = target.rect.width, target.rect.height
        clip = pymupdf.Rect(x0 * w, y0 * h, x1 * w, y1 * h)
        scale = min(4.0, 1598 / max(clip.width, clip.height))
        return target.get_pixmap(
            matrix=pymupdf.Matrix(scale, scale), clip=clip
        ).tobytes("png")
