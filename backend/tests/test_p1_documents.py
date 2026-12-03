import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.mark.parametrize(
    "path",
    ["/documents/jobs", "/documents/00000000-0000-4000-8000-000000000001/content"],
)
def test_document_resources_require_authentication(path):
    with TestClient(app) as client:
        response = client.get(f"/api/v1{path}")
    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_REQUIRED"


def test_markdown_keeps_headings_tables_and_reference_links(tmp_path):
    from app.modules.documents.parsers.markdown import parse_markdown
    from app.modules.documents.parsers.chunks import split_sections

    source = tmp_path / "source.md"
    source.write_text(
        "# 第一章\n\n## 来源\n\n| 要点 | 原文 |\n| --- | --- |\n"
        "| 测试 | [来源](https://example.com/material) |\n\n"
        "```md\n# 示例内容\n```\n\n## 第二节\n\n下一段。",
        encoding="utf-8-sig",
    )
    first, second = split_sections(parse_markdown(source))
    assert first.heading_path == ["第一章", "来源"]
    assert "| 测试 |" in first.text
    assert "https://example.com/material" in first.text
    assert "# 示例内容" in first.text
    assert second.heading_path == ["第一章", "第二节"]


def test_upload_validation_rejects_wrong_content_and_size():
    from io import BytesIO

    from app.core.errors import Problem
    from app.modules.documents.uploads import validate_upload

    with pytest.raises(Problem) as invalid_type:
        validate_upload(BytesIO(b"not a PDF"), "fake.pdf", max_bytes=20)
    assert invalid_type.value.code == "UNSUPPORTED_FILE_TYPE"

    with pytest.raises(Problem) as too_large:
        validate_upload(BytesIO(b"%PDF-1.7"), "report.pdf", max_bytes=3)
    assert too_large.value.code == "FILE_TOO_LARGE"

    stream = BytesIO(b"# title\ntext")
    metadata = validate_upload(stream, "report.md", max_bytes=30)
    assert metadata.kind == "markdown"
    assert metadata.size == 12
    assert stream.tell() == 0


def test_mineru_sections_include_page_headings_and_tables():
    from app.modules.documents.parsers.mineru import _parse_sections

    pages = {
        "pages": [
            {
                "page_idx": 0,
                "blocks": [
                    {"type": "doc_title", "content": "会议记录"},
                    {"type": "paragraph_title", "content": "议题"},
                ],
            },
            {
                "page_idx": 2,
                "blocks": [
                    {
                        "type": "table",
                        "content": "| 项目 | 结果 |",
                        "captions": [{"content": "表 1"}],
                    },
                ],
            },
        ]
    }
    output = _parse_sections(pages, positional_pages=True)
    assert output[-1].page_number == 3
    assert output[-1].heading_path == ["会议记录", "议题"]
    assert output[-1].text == "| 项目 | 结果 |\n\n表 1"


def test_plain_text_upload_checks_all_utf8_bytes_and_keeps_stream_at_start():
    from io import BytesIO

    from app.core.errors import Problem
    from app.modules.documents.uploads import validate_upload

    stream = BytesIO("第一行\r\n💡 第二行".encode("utf-8-sig"))
    metadata = validate_upload(stream, "notes.txt", max_bytes=4096)
    assert metadata.kind == "text"
    assert metadata.media_type == "text/plain; charset=utf-8"
    assert stream.tell() == 0

    for invalid in (b"\xff", b"\0"):
        with pytest.raises(Problem) as invalid_type:
            validate_upload(BytesIO(b"a" * 1500 + invalid), "notes.txt", max_bytes=4096)
        assert invalid_type.value.code == "UNSUPPORTED_FILE_TYPE"


@pytest.mark.parametrize("kind", ["markdown", "text"])
def test_split_text_uses_exact_utf16_offsets_and_lines_for_repeated_content(tmp_path, kind):
    from app.modules.documents.parsers.chunks import split_sections
    from app.modules.documents.parsers.markdown import parse_markdown
    from app.modules.documents.parsers.text import parse_text

    heading = "# 同一标题\r\n" if kind == "markdown" else ""
    body = "  💡 重复句子。\r\n\r\n  💡 重复句子。\r\n"
    original = heading + body + heading + body
    source = tmp_path / ("source.md" if kind == "markdown" else "source.txt")
    source.write_bytes(original.encode("utf-8-sig"))
    parser = parse_markdown if kind == "markdown" else parse_text
    chunks = split_sections(parser(source), max_chars=12)

    encoded = original.encode("utf-16-le")
    offsets = []
    lines = []
    for chunk in chunks:
        start, end = (chunk.source_metadata[key] for key in ("startOffset", "endOffset"))
        assert encoded[start * 2:end * 2].decode("utf-16-le") == chunk.text
        offsets.append(start)
        lines.append(chunk.source_metadata["startLine"])
    assert len(chunks) == 4
    assert offsets == sorted(set(offsets))
    assert lines == ([2, 4, 6, 8] if kind == "markdown" else [1, 3, 4, 6])


def test_mineru_pdf_preserves_normalized_bbox_and_ignores_invalid_coordinates():
    from app.modules.documents.parsers.mineru import _parse_sections

    block = {"type": "text", "content": "引用", "bbox": [.125, .125, .375, .25]}
    parsed = _parse_sections(
        {"pages": [
            {"page_idx": 0, "blocks": [block]},
            {"page_idx": 1, "blocks": [{**block, "bbox": [50, 100, 150, 200]}]},
        ]},
        positional_pages=True,
    )
    assert parsed[0].source_metadata["boxes"] == [
        {"x": .125, "y": .125, "width": .25, "height": .125}
    ]
    assert "boxes" not in parsed[1].source_metadata
