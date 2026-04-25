from __future__ import annotations

import re


def slugify(value: str) -> str:
    value = re.sub(r"[^\w\s-]", "", value, flags=re.UNICODE)
    value = re.sub(r"[-\s]+", "-", value.strip())
    return value.strip("-") or "document"


def fix_split_words(text: str) -> str:
    text = text.replace("\u00a0", " ")
    text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    if any(marker in text for marker in ("Ã¢", "Ã‚", "Ã¯", "â", "Â", "ï")):
        try:
            text = text.encode("latin1").decode("utf-8")
        except UnicodeError:
            pass

    previous = None
    while text != previous:
        previous = text
        text = re.sub(r"\b([A-Z]{1,3})\s+([A-Z]{1,3})\b", r"\1\2", text)

    replacements = {
        "SEEPAGE": "SEE PAGE",
        "Iwill": "I will",
        "Iam": "I am",
    }
    for old, new in replacements.items():
        text = text.replace(old, new)

    return text


def looks_standalone(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    if re.fullmatch(r"[A-Z]\d{1,2}", stripped):
        return True
    if re.fullmatch(r"SEE PAGE \d+ COL \d+", stripped, flags=re.IGNORECASE):
        return True
    if stripped.isupper() and len(stripped.split()) <= 8:
        return True
    return False


def clean_for_articles(text: str) -> str:
    text = fix_split_words(text)
    raw_lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    blocks: list[str] = []
    pending_short: list[str] = []
    current_paragraph: list[str] = []

    def flush_pending_short() -> None:
        nonlocal pending_short
        if pending_short:
            blocks.append(" ".join(pending_short))
            pending_short = []

    def flush_paragraph() -> None:
        nonlocal current_paragraph
        if current_paragraph:
            blocks.append(" ".join(current_paragraph))
            current_paragraph = []

    for line in raw_lines:
        if not line:
            flush_pending_short()
            flush_paragraph()
            continue

        if _is_page_marker(line):
            flush_pending_short()
            flush_paragraph()
            continue

        if looks_standalone(line):
            flush_paragraph()
            pending_short.append(line)
            continue

        if pending_short and len(line.split()) > 6:
            flush_pending_short()

        current_paragraph.append(line)

    flush_pending_short()
    flush_paragraph()
    cleaned = "\n\n".join(blocks)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip() + "\n"


def clean_display_text(text: str) -> str:
    text = fix_split_words(text)
    lines = []
    for line in text.splitlines():
        normalized = re.sub(r"\s+", " ", line).strip()
        if not normalized or _is_page_marker(normalized):
            continue
        lines.append(normalized)
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip() + ("\n" if cleaned.strip() else "")


def reorder_marked_cloud_text(text: str) -> str:
    text = fix_split_words(text).replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    lines = [line for line in lines if line and not _is_page_marker(line)]
    marker_pattern = re.compile(r"^\[(Headline|Caption|Byline|Section|Deck)\]\s*:?\s*(.+)$", flags=re.IGNORECASE)
    marker_matches = [(index, marker_pattern.match(line)) for index, line in enumerate(lines)]
    marker_matches = [(index, match) for index, match in marker_matches if match is not None]
    if not marker_matches:
        return text

    first_marker = marker_matches[0][0]
    last_marker = marker_matches[-1][0]
    before = lines[:first_marker]
    after = lines[last_marker + 1 :]
    headers: dict[str, list[str]] = {"headline": [], "caption": [], "byline": [], "section": [], "deck": []}
    for _, match in marker_matches:
        assert match is not None
        label = match.group(1).lower()
        value = match.group(2).strip()
        if label == "caption" and _looks_like_byline(value):
            label = "byline"
        if value:
            headers[label].append(value)

    leading_text = " ".join(before).strip()
    trailing_text = " ".join(after).strip()
    if not headers["headline"] and _looks_like_headline(leading_text):
        headers["headline"].append(leading_text)
        leading_text = ""
    trailing_text = _remove_trailing_footer(trailing_text)
    trailing_section, trailing_text = _split_leading_section(trailing_text)
    if trailing_section and trailing_section not in headers["section"]:
        headers["section"].append(trailing_section)
    leading_starts_midword = bool(re.match(r"^[a-z]", leading_text))
    if leading_starts_midword and len(leading_text.split()) >= 20 and len(trailing_text.split()) >= 20:
        body_parts = [trailing_text, leading_text]
    else:
        body_parts = [leading_text, trailing_text]

    ordered_parts: list[str] = []
    ordered_parts.extend(headers["section"])
    ordered_parts.extend(headers["headline"])
    ordered_parts.extend(headers["deck"])
    ordered_parts.extend(headers["byline"])
    ordered_parts.extend(part for part in body_parts if part)
    ordered_parts.extend(f"[Caption]: {caption}" for caption in headers["caption"])
    cleaned = "\n\n".join(ordered_parts)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip() + ("\n" if cleaned.strip() else "")


def looks_like_article_text(text: str) -> bool:
    text = fix_split_words(text)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines() if line.strip() and not _is_page_marker(line.strip())]
    if not lines:
        return False

    sentence_marks = text.count(".") + text.count("?") + text.count("!")
    long_lines = sum(1 for line in lines if len(line.split()) >= 8)
    short_lines = sum(1 for line in lines if len(line.split()) <= 4)
    alpha_count = sum(char.isalpha() for char in text)
    return alpha_count >= 120 and (sentence_marks >= 3 or long_lines > short_lines)


def _normalize_line(line: str) -> str:
    line = fix_split_words(line)
    line = re.sub(r"\s+", " ", line).strip()
    replacements = {
        "FROMPAGE": "FROM PAGE",
        "REQUIREMENTSFOR": "REQUIREMENTS FOR",
    }
    for old, new in replacements.items():
        line = line.replace(old, new)
    return line


def _is_page_marker(line: str) -> bool:
    return bool(re.fullmatch(r"\[PAGE \d+\]", line))


def _looks_like_byline(text: str) -> bool:
    words = text.strip().split()
    if not words or len(words) > 6:
        return False
    letters = [char for char in text if char.isalpha()]
    return bool(letters) and text.upper() == text


def _looks_like_headline(text: str) -> bool:
    words = text.strip().split()
    if not words or len(words) > 14:
        return False
    return not text.rstrip().endswith((".", "?", "!", ";", ":"))


def _split_leading_section(text: str) -> tuple[str, str]:
    known_sections = [
        "Special Feature",
        "International",
        "Interview",
        "Travel",
        "Editorial",
        "Opinion",
        "Sports",
        "News",
        "Feature",
        "Features",
        "Culture",
        "Lifestyle",
        "Business",
        "City",
    ]
    for section in known_sections:
        prefix = f"{section} "
        if text.startswith(prefix):
            return section, text[len(prefix) :].strip()
    return "", text


def _remove_trailing_footer(text: str) -> str:
    text = re.sub(r"\s*The Star\s+\d+\s*$", "", text)
    text = re.sub(r"\s*September\s+\d{1,2},\s+\d{4}\s+\d+\s*$", "", text, flags=re.IGNORECASE)
    return text.strip()


def _is_display_block(lines: list[str]) -> bool:
    if not lines:
        return False
    if any(_is_page_marker(line) for line in lines):
        return False
    word_counts = [len(line.split()) for line in lines]
    total_words = sum(word_counts)
    if total_words == 0:
        return False
    if len(lines) <= 4 and total_words <= 24 and max(word_counts) <= 8:
        if not any(line.endswith(".") for line in lines):
            return True
    return False


def clean_newspaper_layout_text(text: str) -> str:
    text = fix_split_words(text).replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = [_normalize_line(line) for line in text.splitlines()]

    def is_marker(line: str) -> bool:
        return bool(
            re.fullmatch(r"(SEE|FROM) PAGE \d+ COL \d+", line, flags=re.IGNORECASE)
            or re.fullmatch(r"MORE ON [A-Z]\d+", line, flags=re.IGNORECASE)
        )

    def is_header(line: str) -> bool:
        return bool(
            re.search(r"\b(MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY)\b", line)
            or line.startswith("Regd. No.")
            or line.startswith("Subscription:")
            or line.startswith("EDITOR & PUBLISHER:")
            or line.startswith("FOUNDER EDITOR:")
            or line.startswith("PRAYER TIMING")
        )

    def is_byline(line: str) -> bool:
        if line in {"SECOND EDITION", "CITY", "INTERNATIONAL", "EDITORIAL", "OPINION", "SPORTS", "NEWS"}:
            return True
        if re.search(r"\b(CORRESPONDENT|REPORTER|REPORT|AGENCIES|AFP|AP|BSS|REUTERS|DESK)\b", line):
            return True
        if line.isupper() and 1 <= len(line.split()) <= 6:
            return True
        return False

    def is_display_line(line: str) -> bool:
        if not line or _is_page_marker(line) or is_marker(line) or is_header(line) or is_byline(line):
            return False
        words = line.split()
        if len(words) <= 10 and len(line) <= 80 and not line.endswith((".", ":", ";")):
            return True
        if len(words) <= 6:
            return True
        return False

    blocks: list[str] = []
    display_buffer: list[str] = []
    body_buffer: list[str] = []

    def flush_display() -> None:
        nonlocal display_buffer
        if display_buffer:
            blocks.append(" ".join(display_buffer))
            display_buffer = []

    def flush_body() -> None:
        nonlocal body_buffer
        if body_buffer:
            blocks.append(" ".join(body_buffer))
            body_buffer = []

    for line in raw_lines:
        if not line:
            flush_display()
            flush_body()
            continue

        if _is_page_marker(line):
            flush_display()
            flush_body()
            continue

        if is_marker(line) or is_header(line) or is_byline(line):
            flush_display()
            flush_body()
            blocks.append(line)
            continue

        if is_display_line(line):
            flush_body()
            display_buffer.append(line)
            if re.search(r"\b[BP]\d{1,2}$", line):
                flush_display()
            continue

        flush_display()
        body_buffer.append(line)

    flush_display()
    flush_body()

    cleaned = "\n\n".join(blocks)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip() + "\n"
