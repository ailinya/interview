from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from app.core.config import get_settings
from app.modules.jobs.service import JobError


def web_search(query: str) -> list[dict]:
    settings = get_settings()
    key = settings.web_search_api_key or settings.bocha_api_key
    if not key or not key.get_secret_value().strip():
        raise JobError("WEB_SEARCH_NOT_CONFIGURED", "未配置博查检索凭据")
    try:
        response = httpx.post(
            f"{str(settings.web_search_base_url).rstrip('/')}/v1/web-search",
            headers={"Authorization": f"Bearer {key.get_secret_value()}"},
            json={"query": query[:300], "count": 6, "summary": True, "freshness": "noLimit"},
            timeout=20,
        )
        response.raise_for_status()
        data = response.json()
        if data.get("code", 200) != 200:
            raise ValueError
        pages = data.get("data", data).get("webPages") or {}
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429:
            raise JobError("WEB_SEARCH_RATE_LIMITED", "联网检索限流，请稍后重试") from None
        raise JobError("WEB_SEARCH_UNAVAILABLE", "联网检索暂不可用") from None
    except (httpx.RequestError, ValueError, TypeError, AttributeError):
        raise JobError("WEB_SEARCH_UNAVAILABLE", "联网检索暂不可用") from None
    citations = []
    for page in pages.get("value", [])[:6]:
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
            citations.append({
                "id": str(uuid4()), "sourceType": "web", "title": title.strip()[:255],
                "excerpt": excerpt.strip()[:4000], "url": url,
            })
    return citations
