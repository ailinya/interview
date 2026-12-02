from functools import lru_cache
from pathlib import Path
from typing import BinaryIO
from urllib.parse import quote

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import get_settings


class StorageUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=8)
def _client(endpoint: str, access_key: str, secret_key: str, region: str):
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=region,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=45,
            retries={"total_max_attempts": 2},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )


def _get_target(*, public: bool = False):
    settings = get_settings()
    endpoint = settings.rustfs_endpoint
    if public:
        endpoint = settings.rustfs_public_endpoint or endpoint
    if not all(
        (
            endpoint,
            settings.rustfs_access_key,
            settings.rustfs_secret_key,
            settings.rustfs_bucket,
        )
    ):
        raise StorageUnavailable("对象存储配置缺失")
    return (
        _client(
            str(endpoint).rstrip("/"),
            settings.rustfs_access_key.get_secret_value(),
            settings.rustfs_secret_key.get_secret_value(),
            settings.rustfs_region,
        ),
        settings.rustfs_bucket,
    )


def store_object(key: str, body: BinaryIO, size: int, media_type: str) -> None:
    client, bucket = _get_target()
    try:
        client.put_object(
            Bucket=bucket,
            Key=key,
            Body=body,
            ContentLength=size,
            ContentType=media_type,
        )
        if client.head_object(Bucket=bucket, Key=key)["ContentLength"] != size:
            raise StorageUnavailable("已上传文件长度与原件不一致")
    except (BotoCoreError, ClientError) as error:
        raise StorageUnavailable("对象存储暂不可用") from error


def download_object(key: str, path: Path) -> None:
    client, bucket = _get_target()
    try:
        client.download_file(bucket, key, str(path))
    except (BotoCoreError, ClientError) as error:
        raise StorageUnavailable("暂时无法读取原文件") from error


def remove_object(key: str) -> None:
    client, bucket = _get_target()
    try:
        client.delete_object(Bucket=bucket, Key=key)
    except (BotoCoreError, ClientError) as error:
        raise StorageUnavailable("暂时无法清理原文件") from error


def sign_get(key: str, filename: str, media_type: str, disposition: str) -> str:
    client, bucket = _get_target(public=True)
    try:
        return client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": bucket,
                "Key": key,
                "ResponseContentDisposition": f"{disposition}; filename*=UTF-8''{quote(filename, safe='')}",
                "ResponseContentType": media_type,
                "ResponseCacheControl": "private, no-store",
            },
            ExpiresIn=get_settings().document_url_ttl_seconds,
        )
    except (BotoCoreError, ClientError) as error:
        raise StorageUnavailable("暂时无法生成访问地址") from error
