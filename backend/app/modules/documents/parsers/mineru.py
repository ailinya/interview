from io import BytesIO
import json
from pathlib import Path
from time import monotonic, sleep
from zipfile import BadZipFile, ZipFile

import httpx

from app.core.config import get_settings
from app.modules.documents.parsers.chunks import Section
from app.modules.jobs.service import JobError


MAX_RESULT_BYTES = 128 * 1024**2
MAX_STRUCTURED_BYTES = 32 * 1024**2
TERMINAL_STATES = {"completed", "failed", "canceled"}


def _trusted_link(client: httpx.Client, value: str, prefix: str) -> httpx.URL:
    url = client.base_url.join(value)
    address = (url.scheme, url.host, url.port)
    base_address = (client.base_url.scheme, client.base_url.host, client.base_url.port)
    base_path = client.base_url.path.rstrip("/")
    if (
        address != base_address
        or url.userinfo
        or not url.path.startswith(base_path + prefix)
    ):
        raise ValueError("Unexpected MinerU artifact URL")
    return url


def _consume_artifact(client: httpx.Client, link: str) -> dict:
    archive = BytesIO()
    with client.stream("GET", _trusted_link(client, link, "/v1/files/")) as result:
        result.raise_for_status()
        for data in result.iter_bytes(64 * 1024):
            if archive.tell() + len(data) > MAX_RESULT_BYTES:
                raise JobError(
                    "PARSER_RESULT_TOO_LARGE", "解析结果超过大小限制", retryable=False
                )
            archive.write(data)
    with ZipFile(archive) as bundle:
        descriptor = bundle.getinfo("structured_content.json")
        if descriptor.file_size > MAX_STRUCTURED_BYTES:
            raise JobError(
                "PARSER_RESULT_TOO_LARGE", "解析正文超过大小限制", retryable=False
            )
        return json.loads(bundle.read(descriptor))


def _normalized_box(value: object) -> dict[str, float] | None:
    # MinerU structured_content retains DocVortex's page-relative [x0, y0, x1, y1].
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    if not all(type(item) in (int, float) for item in value):
        return None
    x0, y0, x1, y1 = value
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        return None
    return {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}


def _parse_sections(structured: dict, *, positional_pages: bool) -> list[Section]:
    sections: list[Section] = []
    titles: dict[int, str] = {}
    for page in structured["pages"]:
        page_number = page["page_idx"] + 1 if positional_pages else None
        for block in page["blocks"]:
            kind = block.get("type", "text")
            text = block["content"].strip()
            notes = [
                note["content"].strip()
                for name in ("captions", "footnotes")
                for note in block.get(name, [])
                if note["content"].strip()
            ]
            if not text and not notes:
                continue
            if kind in ("doc_title", "paragraph_title"):
                level = block.get("level") or (1 if kind == "doc_title" else 2)
                titles = {
                    depth: title for depth, title in titles.items() if depth < level
                }
                titles[level] = text
            metadata = {"blockType": kind, "parser": "mineru"}
            if positional_pages and (box := _normalized_box(block.get("bbox"))):
                metadata["boxes"] = [box]
            sections.append(
                Section(
                    text="\n\n".join(part for part in (text, *notes) if part),
                    page_number=page_number,
                    heading_path=list(titles.values()),
                    source_metadata=metadata,
                )
            )
    return sections


def _submit(client: httpx.Client, path: Path) -> str:
    size = path.stat().st_size
    accepted = client.post(
        "v1/tasks",
        json={
            "files": [{"file_name": path.name, "bytes": size}],
            "output_formats": ["default"],
        },
    )
    accepted.raise_for_status()
    response = accepted.json()
    action = response["files"][0]["upload"]
    headers = {**action["headers"], "Content-Length": str(size)}
    with path.open("rb") as file:
        upload = client.put(
            _trusted_link(client, action["url"], "/v1/tasks/"),
            headers=headers,
            content=iter(lambda: file.read(64 * 1024), b""),
        )
    upload.raise_for_status()
    return response["task_id"]


def _wait(client: httpx.Client, task_id: str) -> dict:
    if not task_id or not all(part.isalnum() or part in ("-", "_") for part in task_id):
        raise ValueError("Invalid MinerU task ID")
    deadline = monotonic() + 900
    while monotonic() < deadline:
        response = client.get(f"v1/tasks/{task_id}")
        response.raise_for_status()
        file = response.json()["files"][0]
        if file["status"] in TERMINAL_STATES:
            if file["status"] == "completed":
                return file
            error_code = (file.get("error") or {}).get("code")
            if error_code in {
                "unsupported_format",
                "unsupported_file_type",
                "unsupported_extension",
                "invalid_file",
                "file_too_large",
            }:
                raise JobError(
                    "DOCUMENT_PARSE_INVALID", "所选文件格式无法解析", retryable=False
                )
            raise JobError("DOCUMENT_PARSE_FAILED", "文档解析失败")
        sleep(2)
    raise JobError("DOCUMENT_PARSE_TIMEOUT", "文档解析等待超时")


def parse_document(path: Path) -> list[Section]:
    endpoint = get_settings().mineru_base_url
    if not endpoint:
        raise JobError("PARSER_UNAVAILABLE", "文档解析服务尚未配置")
    try:
        with httpx.Client(
            base_url=str(endpoint), timeout=60, trust_env=False
        ) as client:
            task = _submit(client, path)
            result = _wait(client, task)
            structured = _consume_artifact(client, result["result_url"])
        return _parse_sections(
            structured, positional_pages=path.suffix in {".pdf", ".ppt", ".pptx"}
        )
    except httpx.HTTPStatusError as error:
        if error.response.status_code in (400, 413, 415, 422):
            raise JobError(
                "DOCUMENT_PARSE_INVALID",
                "文件不符合解析服务的格式或大小要求",
                retryable=False,
            ) from error
        raise JobError("PARSER_UNAVAILABLE", "文档解析服务暂不可用") from error
    except httpx.HTTPError as error:
        raise JobError("PARSER_UNAVAILABLE", "文档解析服务暂不可用") from error
    except (ValueError, KeyError, IndexError, TypeError, BadZipFile) as error:
        raise JobError("PARSER_OUTPUT_INVALID", "文档解析返回了无效结果") from error
