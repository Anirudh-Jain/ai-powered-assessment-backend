"""Turns files, web pages and pasted text into short, labelled passages.

The document libraries are slow to import, so each is loaded on first use to keep
server starts fast.
"""

import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import PurePath

# About 40 pages. Keeps a source within the free embedding quota per minute.
MAX_SOURCE_CHARS = 100_000
MAX_PDF_PAGES = 300
MAX_UNZIPPED_BYTES = 50 * 1024 * 1024
PASSAGE_CHARS = 1_200
MAX_LOCATION_CHARS = 200

_HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*$")


class ExtractionError(Exception):
    """The material cannot be used. The message is shown to the teacher."""


@dataclass(frozen=True)
class Section:
    text: str
    location: str | None = None


def read_file(filename: str, content: bytes) -> list[Section]:
    reader = _READERS.get(PurePath(filename).suffix.lower())
    if reader is None:
        raise ExtractionError("Use a PDF, Word (.docx), text or Markdown file")
    return reader(content)


def read_web_page(html: bytes) -> tuple[str | None, list[Section]]:
    """Return the page title and its main text, without menus and footers."""
    import trafilatura

    page = trafilatura.bare_extraction(
        html,
        with_metadata=True,
        include_comments=False,
        # The "[edit]" links and footnote numbers on Wikipedia and similar sites.
        prune_xpath=[
            "//*[contains(@class, 'mw-editsection')]",
            "//sup[contains(@class, 'reference')]",
        ],
    )
    if page is None:
        return None, []
    sections = []
    heading = None
    blocks: list[str] = []
    for element in page.body:
        if element.tag == "head":
            sections.append(Section("\n\n".join(blocks), heading))
            heading, blocks = _one_line(element) or None, []
        else:
            blocks.append(_read_block(element))
        blocks.append((element.tail or "").strip())
    return page.title, [*sections, Section("\n\n".join(blocks), heading)]


def _read_block(element) -> str:
    if element.tag == "list":
        return "\n".join(_list_lines(element))
    if element.tag == "table":
        rows = ([_one_line(cell) for cell in row] for row in element.iter("row"))
        return "\n".join(" | ".join(row) for row in rows if any(row))
    if element.tag in ("code", "quote"):
        return _raw_text(element)  # line breaks matter here
    return _one_line(element)


def _list_lines(element) -> list[str]:
    lines = []
    for number, item in enumerate(element.iterchildren("item"), start=1):
        marker = f"{number}." if element.get("rend") == "ol" else "-"
        lines.append(f"{marker} {_one_line(item)}")
        for nested in item.iterchildren("list"):
            lines += _list_lines(nested)
    return lines


def _one_line(element) -> str:
    return " ".join(_raw_text(element).split())


def _raw_text(element) -> str:
    """All text inside, except nested lists, which get lines of their own."""
    pieces = [element.text or ""]
    for child in element:
        if child.tag != "list":
            pieces.append(_raw_text(child))
        if child.tag in ("p", "lb", "list", "quote"):
            pieces.append("\n")
        pieces.append(child.tail or "")
    return "".join(pieces)


def read_markdown(text: str) -> list[Section]:
    sections: list[Section] = []
    heading = None
    lines: list[str] = []
    in_code = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
        match = None if in_code else _HEADING.match(line)
        if match:
            sections.append(Section("\n".join(lines), heading))
            heading, lines = match.group(1), []
        else:
            lines.append(line)
    return [*sections, Section("\n".join(lines), heading)]


def _read_markdown_file(content: bytes) -> list[Section]:
    return read_markdown(_decode(content))


def _read_plain(content: bytes) -> list[Section]:
    return [Section(_decode(content))]


def _decode(content: bytes) -> str:
    is_utf16 = content[:2] in (b"\xff\xfe", b"\xfe\xff")
    for encoding in ("utf-8-sig", "utf-16" if is_utf16 else "cp1252"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ExtractionError("This file does not look like text")


def _read_pdf(content: bytes) -> list[Section]:
    from pypdf import PdfReader

    try:
        pdf = PdfReader(io.BytesIO(content))
        if pdf.is_encrypted and not pdf.decrypt(""):
            raise ExtractionError("This PDF needs a password")
        if len(pdf.pages) > MAX_PDF_PAGES:
            raise ExtractionError(f"Use a PDF with at most {MAX_PDF_PAGES} pages")
        sections = []
        length = 0
        for number, page in enumerate(pdf.pages, start=1):
            text = page.extract_text()
            sections.append(Section(text, f"Page {number}"))
            length += len(text)
            if length > 2 * MAX_SOURCE_CHARS:
                break  # already too long, which split_passages reports
    except ExtractionError:
        raise
    except Exception as exc:  # pypdf raises many types for damaged files
        raise ExtractionError("This PDF could not be read") from exc
    if not any(section.text.strip() for section in sections):
        raise ExtractionError("This PDF has no selectable text. It may be a scan")
    return sections


def _read_word(content: bytes) -> list[Section]:
    from docx import Document
    from docx.table import Table

    try:
        # A small .docx can unzip to something huge, so check before parsing.
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if sum(part.file_size for part in archive.infolist()) > MAX_UNZIPPED_BYTES:
                raise ExtractionError("This Word file is too large")
        sections = []
        heading = None
        blocks: list[str] = []
        for block in Document(io.BytesIO(content)).iter_inner_content():
            if isinstance(block, Table):
                rows = (
                    " | ".join(cell.text.strip() for cell in row.cells)
                    for row in block.rows
                )
                blocks.append("\n".join(rows))
            elif block.style and block.style.name.startswith(("Heading", "Title")):
                sections.append(Section("\n\n".join(blocks), heading))
                heading, blocks = block.text.strip() or None, []
            else:
                blocks.append(block.text)
        return [*sections, Section("\n\n".join(blocks), heading)]
    except ExtractionError:
        raise
    except Exception as exc:  # python-docx raises many types for damaged files
        raise ExtractionError("This Word file could not be read") from exc


_READERS = {
    ".pdf": _read_pdf,
    ".docx": _read_word,
    ".md": _read_markdown_file,
    ".txt": _read_plain,
}


def split_passages(sections: list[Section]) -> list[Section]:
    """Split sections into passages short enough to search and quote."""
    passages = [
        Section(text, _tidy(section.location or "")[:MAX_LOCATION_CHARS] or None)
        for section in sections
        for text in _split(_tidy(section.text))
    ]
    if not passages:
        raise ExtractionError("No readable text was found")
    if sum(len(passage.text) for passage in passages) > MAX_SOURCE_CHARS:
        raise ExtractionError(
            f"This is too long. The limit is {MAX_SOURCE_CHARS:,} characters, about "
            "40 pages, so split it into smaller parts"
        )
    return passages


def _tidy(text: str) -> str:
    # PostgreSQL cannot store NUL or the half characters some PDFs contain.
    text = text.replace("\x00", "").encode("utf-8", "ignore").decode()
    lines = (re.sub(r"\s+", " ", line).strip() for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# Tried in order: paragraphs, then lines, sentences and words.
_BREAKS = (
    (re.compile(r"\n\n"), "\n\n"),
    (re.compile(r"\n"), "\n"),
    (re.compile(r"(?<=[.!?]) "), " "),
    (re.compile(r" "), " "),
)


def _split(text: str, level: int = 0) -> list[str]:
    """Break text at the largest natural boundary that keeps pieces short."""
    if len(text) <= PASSAGE_CHARS:
        return [text] if text else []
    if level == len(_BREAKS):
        return [
            text[start : start + PASSAGE_CHARS]
            for start in range(0, len(text), PASSAGE_CHARS)
        ]
    pattern, joiner = _BREAKS[level]
    pieces: list[str] = []
    for part in pattern.split(text):
        if pieces and len(pieces[-1]) + len(joiner) + len(part) <= PASSAGE_CHARS:
            pieces[-1] += joiner + part
        else:
            pieces.extend(_split(part, level + 1))
    return pieces
