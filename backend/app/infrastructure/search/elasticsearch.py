from collections.abc import Sequence
import json
from uuid import UUID

import httpx

from app.core.config import get_settings
from app.modules.documents.models import DocumentChunk


INDEX = "zhiyu-document-chunks-v1"
CHUNK_MAPPING = {
    "dynamic": "strict",
    "properties": {
        "version_id": {"type": "keyword"},
        "content": {"type": "text", "analyzer": "cjk"},
    },
}


class TextIndexUnavailable(RuntimeError):
    pass


def _client() -> httpx.Client:
    url = get_settings().elasticsearch_url
    if not url:
        raise TextIndexUnavailable("全文索引配置缺失")
    return httpx.Client(base_url=str(url), timeout=30, trust_env=False)


def _create_index(client: httpx.Client) -> None:
    response = client.put(f"/{INDEX}", json={"mappings": CHUNK_MAPPING})
    if response.status_code == 400:
        if (
            response.json().get("error", {}).get("type")
            == "resource_already_exists_exception"
        ):
            return
    response.raise_for_status()


def index_chunks(version_id: UUID, chunks: Sequence[DocumentChunk]) -> None:
    try:
        with _client() as client:
            _create_index(client)
            for start in range(0, len(chunks), 200):
                records = []
                for chunk in chunks[start : start + 200]:
                    records.extend(
                        [
                            {"index": {"_id": str(chunk.id)}},
                            {
                                "version_id": str(version_id),
                                "content": "\n".join(
                                    [*chunk.heading_path, chunk.content]
                                ),
                            },
                        ]
                    )
                response = client.post(
                    f"/{INDEX}/_bulk",
                    params={"refresh": "wait_for"},
                    headers={"Content-Type": "application/x-ndjson"},
                    content="".join(
                        json.dumps(row, ensure_ascii=False) + "\n" for row in records
                    ).encode(),
                )
                response.raise_for_status()
                if response.json()["errors"]:
                    raise TextIndexUnavailable("全文索引写入不完整")

            response = client.post(
                f"/{INDEX}/_count",
                json={"query": {"term": {"version_id": str(version_id)}}},
            )
            response.raise_for_status()
            if response.json()["count"] != len(chunks):
                raise TextIndexUnavailable("全文索引尚未完整可检索")
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise TextIndexUnavailable("全文索引暂不可用") from error


def search_chunks(query: str, *, version_ids: list[UUID], limit: int) -> list[UUID]:
    if not version_ids:
        return []
    try:
        with _client() as client:
            response = client.post(
                f"/{INDEX}/_search",
                json={
                    "_source": False,
                    "size": limit,
                    "query": {
                        "bool": {
                            "must": [{"match": {"content": query}}],
                            "filter": [
                                {
                                    "terms": {
                                        "version_id": [
                                            str(item) for item in version_ids
                                        ]
                                    }
                                }
                            ],
                        }
                    },
                },
            )
            if response.status_code == 404:
                return []
            response.raise_for_status()
            return [UUID(hit["_id"]) for hit in response.json()["hits"]["hits"]]
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise TextIndexUnavailable("全文索引暂不可用") from error


def remove_versions(version_ids: list[str]) -> None:
    if not version_ids:
        return
    try:
        with _client() as client:
            response = client.post(
                f"/{INDEX}/_delete_by_query",
                params={"refresh": "true"},
                json={"query": {"terms": {"version_id": version_ids}}},
            )
            if response.status_code == 404:
                return
            response.raise_for_status()
            result = response.json()
            if result["timed_out"] or result["failures"]:
                raise TextIndexUnavailable("全文索引清理不完整")
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise TextIndexUnavailable("全文索引暂不可用") from error
