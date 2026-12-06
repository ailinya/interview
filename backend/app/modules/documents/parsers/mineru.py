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
UPLOAD_HOST = "mineru.oss-cn-shanghai.aliyuncs.com"
RESULT_HOST = "cdn-mineru.openxlab.org.cn"
INVALID_FILE_CODES = {"-60002", "-60003", "-60004", "-60005", "-60006", "-60015"}


def _trusted_link(value: str, host: str) -> httpx.URL:
    url = httpx.URL(value)
    if url.scheme != "https" or url.host != host or url.port not in (None, 443) or url.userinfo:
        raise ValueError("Unexpected MinerU artifact URL")
    return url


def _consume_artifact(client: httpx.Client, link: str) -> list[dict]:
    archive = BytesIO()
    with client.stream("GET", _trusted_link(link, RESULT_HOST)) as result:
        result.raise_for_status()
        for data in result.iter_bytes(64 * 1024):
            if archive.tell() + len(data) > MAX_RESULT_BYTES:
                raise JobError(
                    "PARSER_RESULT_TOO_LARGE", "解析结果超过大小限制", retryable=False
                )
            archive.write(data)
    with ZipFile(archive) as bundle:
        candidates = [
            entry for entry in bundle.infolist()
            if entry.filename.endswith("_content_list.json")
            or entry.filename.rsplit("/", 1)[-1] == "content_list.json"
        ]
        if len(candidates) != 1:
            raise ValueError("Expected one MinerU content list")
        descriptor = candidates[0]
        if descriptor.file_size > MAX_STRUCTURED_BYTES:
            raise JobError(
                "PARSER_RESULT_TOO_LARGE", "解析正文超过大小限制", retryable=False
            )
        items = json.loads(bundle.read(descriptor))
        if not isinstance(items, list):
            raise ValueError("Invalid MinerU content list")
        return items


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


def _cloud_pages(items: list[dict]) -> dict:
    pages: dict[int, list[dict]] = {}
    for item in items:
        page_index = item["page_idx"]
        if type(page_index) is not int or page_index < 0:
            raise ValueError("Invalid MinerU page index")
        kind = item["type"]
        if kind in ("header", "footer", "page_number", "discarded"):
            continue
        level = item.get("text_level")
        content = item.get("text", "")
        if kind == "table":
            content = item.get("table_body", "")
        elif kind == "list":
            content = "\n".join(item.get("list_items") or [])
        box = item.get("bbox")
        if isinstance(box, list) and all(type(value) in (int, float) for value in box):
            box = [value / 1000 for value in box]
        block = {
            "type": "paragraph_title" if kind == "text" and level else kind,
            "content": content,
            "level": level,
            "bbox": box,
            "captions": [{"content": note} for note in item.get(f"{kind}_caption") or []],
            "footnotes": [{"content": note} for note in item.get(f"{kind}_footnote") or []],
        }
        pages.setdefault(page_index, []).append(block)
    return {"pages": [{"page_idx": index, "blocks": blocks} for index, blocks in sorted(pages.items())]}


def _api_data(response: httpx.Response) -> dict:
    response.raise_for_status()
    payload = response.json()
    code = str(payload["code"])
    if code == "0":
        return payload["data"]
    if code in ("A0202", "A0211"):
        raise JobError("PARSER_AUTH_FAILED", "MinerU API Token 无效或已过期")
    if code == "-60018":
        raise JobError("PARSER_QUOTA_EXCEEDED", "MinerU 今日解析额度已用完")
    if code in INVALID_FILE_CODES:
        raise JobError(
            "DOCUMENT_PARSE_INVALID",
            "MinerU 无法读取该文件，或文件超过大小或页数限制",
            retryable=False,
        )
    raise JobError("PARSER_UNAVAILABLE", "MinerU 在线解析服务暂不可用")


def _submit(api: httpx.Client, storage: httpx.Client, path: Path) -> str:
    size = path.stat().st_size
    accepted = _api_data(
        api.post(
            "api/v4/file-urls/batch",
            json={"files": [{"name": path.name}], "model_version": "vlm"},
        )
    )
    batch_id = accepted["batch_id"]
    if not batch_id or not batch_id.isascii() or not batch_id.replace("-", "").isalnum():
        raise ValueError("Invalid MinerU batch ID")
    link = _trusted_link(accepted["file_urls"][0], UPLOAD_HOST)
    with path.open("rb") as file:
        upload = storage.put(
            link,
            headers={"Content-Length": str(size)},
            content=iter(lambda: file.read(64 * 1024), b""),
        )
    upload.raise_for_status()
    return batch_id


def _wait(api: httpx.Client, batch_id: str) -> str:
    deadline = monotonic() + 900
    while monotonic() < deadline:
        data = _api_data(api.get(f"api/v4/extract-results/batch/{batch_id}"))
        results = data["extract_result"]
        if results:
            file = results[0]
            state = file["state"]
            if state == "done":
                return file["full_zip_url"]
            if state == "failed":
                raise JobError("DOCUMENT_PARSE_FAILED", "MinerU 在线文档解析失败")
            if state not in {"waiting-file", "pending", "running", "converting"}:
                raise ValueError("Unknown MinerU task state")
        sleep(2)
    raise JobError("DOCUMENT_PARSE_TIMEOUT", "文档解析等待超时")


def parse_document(path: Path) -> list[Section]:
    settings = get_settings()
    if not settings.mineru_api_token or not settings.mineru_api_token.get_secret_value().strip():
        raise JobError("PARSER_UNAVAILABLE", "请配置 MINERU_API_TOKEN 以启用在线文档解析")
    if settings.mineru_api_base.scheme != "https" or settings.mineru_api_base.username:
        raise JobError("PARSER_UNAVAILABLE", "MINERU_API_BASE 必须使用 HTTPS")
    headers = {"Authorization": f"Bearer {settings.mineru_api_token.get_secret_value().strip()}"}
    try:
        with (
            httpx.Client(
                base_url=str(settings.mineru_api_base), headers=headers, timeout=60, trust_env=False
            ) as api,
            httpx.Client(timeout=60, trust_env=False) as storage,
        ):
            batch_id = _submit(api, storage, path)
            items = _consume_artifact(storage, _wait(api, batch_id))
        return _parse_sections(
            _cloud_pages(items), positional_pages=path.suffix.lower() in {".pdf", ".ppt", ".pptx"}
        )
    except httpx.HTTPStatusError as error:
        if error.request.url.host == settings.mineru_api_base.host:
            if error.response.status_code in (401, 403):
                raise JobError("PARSER_AUTH_FAILED", "MinerU API Token 无效或已过期") from error
            if error.response.status_code == 429:
                raise JobError("PARSER_QUOTA_EXCEEDED", "MinerU 请求达到限额，请稍后重试") from error
        if error.response.status_code in (400, 413, 415, 422):
            raise JobError(
                "DOCUMENT_PARSE_INVALID",
                "文件不符合解析服务的格式或大小要求",
                retryable=False,
            ) from error
        raise JobError("PARSER_UNAVAILABLE", "文档解析服务暂不可用") from error
    except httpx.HTTPError as error:
        raise JobError("PARSER_UNAVAILABLE", "文档解析服务暂不可用") from error
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, BadZipFile, httpx.InvalidURL) as error:
        raise JobError("PARSER_OUTPUT_INVALID", "文档解析返回了无效结果") from error
