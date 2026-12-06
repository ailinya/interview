import json
from io import BytesIO
from zipfile import ZipFile

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.modules.documents.parsers import mineru
from app.modules.jobs.service import JobError


@pytest.fixture
def cloud_settings(monkeypatch):
    settings = Settings(
        _env_file=None,
        mineru_api_base="https://mineru.net",
        mineru_api_token=SecretStr("test-token"),
    )
    monkeypatch.setattr(mineru, "get_settings", lambda: settings)
    monkeypatch.setattr(mineru, "sleep", lambda seconds: None)
    return settings


def test_cloud_upload_and_result_keep_pdf_citations(tmp_path, monkeypatch, cloud_settings):
    archive = BytesIO()
    with ZipFile(archive, "w") as bundle:
        bundle.writestr(
            "result/input_content_list.json",
            json.dumps([
                {"type": "text", "text": "Heading", "text_level": 2, "page_idx": 0},
                {
                    "type": "table", "table_body": "<table></table>",
                    "table_caption": ["Caption"], "table_footnote": ["Footnote"],
                    "page_idx": 1, "bbox": [125, 250, 375, 500],
                },
            ]),
        )

    requested = []

    def handle(request):
        requested.append(request.method)
        if request.url.host == "mineru.net":
            assert request.headers["Authorization"] == "Bearer test-token"
            if request.method == "POST":
                assert request.url.path == "/api/v4/file-urls/batch"
                assert json.loads(request.content) == {
                    "files": [{"name": "input.pdf"}], "model_version": "vlm",
                }
                return httpx.Response(200, json={"code": 0, "data": {
                    "batch_id": "batch-1",
                    "file_urls": ["https://mineru.oss-cn-shanghai.aliyuncs.com/upload"],
                }})
            assert request.url.path == "/api/v4/extract-results/batch/batch-1"
            result = {"state": "running"} if requested.count("GET") == 1 else {
                "state": "done", "full_zip_url": "https://cdn-mineru.openxlab.org.cn/result.zip",
            }
            return httpx.Response(200, json={"code": 0, "data": {"extract_result": [result]}})
        assert "Authorization" not in request.headers
        if request.method == "PUT":
            assert request.url.host == "mineru.oss-cn-shanghai.aliyuncs.com"
            assert request.headers["Content-Length"] == "8"
            assert request.content == b"%PDF-1.7"
            return httpx.Response(200)
        assert request.url.host == "cdn-mineru.openxlab.org.cn"
        return httpx.Response(200, content=archive.getvalue())

    client = httpx.Client
    monkeypatch.setattr(mineru.httpx, "Client", lambda **kwargs: client(
        transport=httpx.MockTransport(handle), **kwargs,
    ))
    source = tmp_path / "input.pdf"
    source.write_bytes(b"%PDF-1.7")

    sections = mineru.parse_document(source)

    assert requested == ["POST", "PUT", "GET", "GET", "GET"]
    assert sections[1].text == "<table></table>\n\nCaption\n\nFootnote"
    assert sections[1].page_number == 2
    assert sections[1].heading_path == ["Heading"]
    assert sections[1].source_metadata["boxes"] == [
        {"x": .125, "y": .25, "width": .25, "height": .25},
    ]


@pytest.mark.parametrize(
    ("response", "code", "retryable"),
    [
        ({"code": "A0211"}, "PARSER_AUTH_FAILED", True),
        ({"code": -60018}, "PARSER_QUOTA_EXCEEDED", True),
        ({"code": -60006}, "DOCUMENT_PARSE_INVALID", False),
        ({"code": 0, "data": {"batch_id": "batch-1", "file_urls": [
            "https://unrelated.example/upload",
        ]}}, "PARSER_OUTPUT_INVALID", True),
    ],
)
def test_cloud_reports_api_errors_without_sending_document(
    tmp_path, monkeypatch, cloud_settings, response, code, retryable,
):
    def handle(request):
        assert request.method == "POST" and request.url.host == "mineru.net"
        return httpx.Response(200, json=response)

    client = httpx.Client
    monkeypatch.setattr(mineru.httpx, "Client", lambda **kwargs: client(
        transport=httpx.MockTransport(handle), **kwargs,
    ))
    source = tmp_path / "input.pdf"
    source.write_bytes(b"%PDF-1.7")
    with pytest.raises(JobError) as failure:
        mineru.parse_document(source)
    assert failure.value.failure["code"] == code
    assert failure.value.failure["retryable"] is retryable


def test_cloud_requires_api_token(tmp_path, monkeypatch):
    monkeypatch.delenv("MINERU_API_TOKEN", raising=False)
    monkeypatch.setattr(mineru, "get_settings", lambda: Settings(_env_file=None))
    with pytest.raises(JobError, match="PARSER_UNAVAILABLE") as failure:
        mineru.parse_document(tmp_path / "input.pdf")
    assert "MINERU_API_TOKEN" in failure.value.failure["message"]
