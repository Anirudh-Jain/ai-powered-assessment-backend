import pytest

from src.services import extraction
from src.services.extraction import ExtractionError, Section, split_passages


def make_pdf(*pages: str) -> bytes:
    """Build a minimal PDF with one line of text on each page."""
    kids = " ".join(f"{4 + 2 * index} 0 R" for index in range(len(pages)))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for index, text in enumerate(pages):
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
        page = (
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Contents {5 + 2 * index} 0 R "
            "/Resources << /Font << /F1 3 0 R >> >> >>"
        )
        objects += [
            page,
            f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        ]
    body = "%PDF-1.4\n"
    offsets = []
    for number, item in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{item}\nendobj\n"
    table = "".join(f"{offset:010} 00000 n \n" for offset in offsets)
    size = len(objects) + 1
    body += (
        f"xref\n0 {size}\n0000000000 65535 f \n{table}"
        f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{len(body)}\n%%EOF"
    )
    return body.encode("ascii")


def test_pdf_passages_know_their_page():
    sections = extraction.read_file("a.PDF", make_pdf("First page", "", "Third page"))
    assert split_passages(sections) == [
        Section("First page", "Page 1"),
        Section("Third page", "Page 3"),
    ]


def test_scanned_pdf_is_explained():
    with pytest.raises(ExtractionError, match="scan"):
        extraction.read_file("a.pdf", make_pdf("", ""))


def test_markdown_headings_label_sections():
    text = "Before\n# One #\nfirst\n```\n# not a heading\n```\n## Two\nsecond"
    assert split_passages(extraction.read_markdown(text)) == [
        Section("Before"),
        Section("first\n```\n# not a heading\n```", "One"),
        Section("second", "Two"),
    ]


def test_web_page_drops_navigation():
    body = "<p>" + "The mantle moves slowly under the crust. " * 8 + "</p>"
    html = (
        "<html><head><title>Plates</title></head><body><nav><a href='/'>Home</a>"
        f"<a href='/x'>Pricing</a></nav><article><h1>Plates</h1>{body}"
        f"<h2>Edges</h2>{body}</article></body></html>"
    )
    title, sections = extraction.read_web_page(html.encode())
    passages = split_passages(sections)
    assert title == "Plates"
    assert [passage.location for passage in passages] == ["Plates", "Edges"]
    assert "Pricing" not in "".join(passage.text for passage in passages)


def test_web_page_text_has_no_markup():
    filler = "<p>" + "The mantle moves slowly under the crust. " * 8 + "</p>"
    html = f"""<html><head><title>Fire</title></head><body><article>
      <h1>Fire <em>safety</em></h1>{filler}
      <p>Use <strong>CO<sub>2</sub></strong> on <a href="/x">cables</a> and
      <code>a[0]</code>.<sup class="reference">[1]</sup></p>
      <h2>Steps<span class="mw-editsection">[edit]</span></h2>{filler}
      <ol><li>Pull the <b>pin</b><ul><li>Twist first</li></ul></li><li>Aim low</li></ol>
      <table><tr><th>Class</th><th>Fuel</th></tr><tr><td>A</td><td>Wood</td></tr></table>
      <pre>line one\nline two</pre>{filler}
    </article></body></html>"""
    _, sections = extraction.read_web_page(html.encode())
    first, second = (s for s in sections if s.text.strip())
    assert (first.location, second.location) == ("Fire safety", "Steps")
    assert first.text.strip().endswith("Use CO2 on cables and a[0].")
    assert "1. Pull the pin\n- Twist first\n2. Aim low" in second.text
    assert "Class | Fuel\nA | Wood" in second.text
    assert "line one\nline two" in second.text


def test_empty_web_page():
    _, sections = extraction.read_web_page(b"<html><body></body></html>")
    assert not any(section.text.strip() for section in sections)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_text_encodings(encoding):
    [section] = extraction.read_file("a.txt", "Café".encode(encoding))
    assert section.text == "Café"


def test_unstorable_characters_are_dropped():
    assert split_passages([Section("a\x00b\ud800  c")]) == [Section("ab c")]


@pytest.mark.parametrize("separator", ["\n\n", "\n", ". ", " ", ""])
def test_long_text_is_split_without_losing_any(separator):
    text = separator.join(["abcdefghi"] * 600)
    passages = [passage.text for passage in split_passages([Section(text)])]
    assert len(passages) > 1
    assert max(map(len, passages)) <= extraction.PASSAGE_CHARS
    assert "".join("".join(passages).split()) == "".join(text.split())
    if separator:
        assert all(passage.startswith("abc") for passage in passages)


def test_length_limit():
    with pytest.raises(ExtractionError, match="too long"):
        split_passages([Section("a" * (extraction.MAX_SOURCE_CHARS + 1))])
