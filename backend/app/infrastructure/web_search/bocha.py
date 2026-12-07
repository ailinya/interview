import re
import unicodedata
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from app.core.config import get_settings
from app.modules.jobs.service import JobError


PRIVATE_QUERY_TEXT = re.compile(
    r"(?i)[\w.+-]+@[\w.-]+\.[a-z]{2,}|"
    r"\b(?:localhost|127(?:\.\d{1,3}){3}|10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|"
    r"172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}|[\w.-]+\.(?:local|internal))\b|"
    r"\b(?:sk-[\w-]{12,}|AKIA[A-Z0-9]{16}|bearer\s+[\w.-]{8,})\b|"
    r"(?:api[_ -]?key|password|secret|token|密钥|密码|内部编号)\s*[:=：]\s*\S+|"
    r"(?:内部项目|内部报价|保密内容|采购底价)[^，。；！？\r\n]*|"
    r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)"
)


def contains_private_query_text(query: str) -> bool:
    normalized = unicodedata.normalize("NFKC", query)
    return bool(PRIVATE_QUERY_TEXT.search(normalized) or re.search(r"[\x00-\x1f\x7f]", normalized))


def redact_private_query_text(text: str) -> str:
    return PRIVATE_QUERY_TEXT.sub("[已移除]", unicodedata.normalize("NFKC", text))


def web_search(query: str, *, include_metadata: bool = False, timeout: float = 20) -> list[dict]:
    if contains_private_query_text(query):
        raise JobError("WEB_SEARCH_PRIVATE_QUERY", "检索词包含非公开信息", retryable=False)
    settings = get_settings()
    key = settings.web_search_api_key or settings.bocha_api_key
    if not key or not key.get_secret_value().strip():
        raise JobError("WEB_SEARCH_NOT_CONFIGURED", "未配置博查检索凭据")
    try:
        response = httpx.post(
            f"{str(settings.web_search_base_url).rstrip('/')}/v1/web-search",
            headers={"Authorization": f"Bearer {key.get_secret_value()}"},
            json={"query": query[:300], "count": 6, "summary": True, "freshness": "noLimit"},
            timeout=timeout,
        )
        response.raise_for_status()
        data = response.json()
        if data.get("code", 200) != 200:
            raise ValueError
        pages = data.get("data", data).get("webPages")
        results = [] if pages is None else pages.get("value", [])
        if not isinstance(results, list):
            raise ValueError
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429:
            raise JobError("WEB_SEARCH_RATE_LIMITED", "联网检索限流，请稍后重试") from None
        raise JobError("WEB_SEARCH_UNAVAILABLE", "联网检索暂不可用") from None
    except (httpx.RequestError, ValueError, TypeError, AttributeError):
        raise JobError("WEB_SEARCH_UNAVAILABLE", "联网检索暂不可用") from None
    citations = []
    for page in results[:6]:
        if not isinstance(page, dict):
            continue
        title, url = page.get("name"), page.get("url")
        excerpt = page.get("summary") or page.get("snippet")
        if not all(isinstance(value, str) and value.strip() for value in (title, url, excerpt)):
            continue
        try:
            parsed = urlsplit(url)
        except ValueError:
            continue
        if parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username:
            result = {
                "id": str(uuid4()), "sourceType": "web", "title": title.strip()[:255],
                "excerpt": excerpt.strip()[:4000], "url": url,
            }
            if include_metadata:
                site = page.get("siteName")
                published = page.get("datePublished")
                result["sourceName"] = site[:255] if isinstance(site, str) else None
                result["publishedAt"] = published if isinstance(published, str) else None
            citations.append(result)
    return citations
