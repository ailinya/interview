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
