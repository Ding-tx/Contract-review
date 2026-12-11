"""对象存储：Protocol、S3 / MinIO 实现与内存实现（布局见 docs/design/数据模型.md §4）。"""

from __future__ import annotations

import time
from contextlib import AbstractAsyncContextManager
from typing import Any, Protocol, runtime_checkable
from urllib.parse import quote

from aiobotocore.session import get_session  # type: ignore[import-untyped]
from botocore.exceptions import ClientError  # type: ignore[import-untyped]

from adp_core.errors import NOT_FOUND, AppError
from adp_core.fastapi.app import ReadinessCheck


class ObjectNotFoundError(AppError):
    """对象不存在（10004）。"""

    def __init__(self, key: str) -> None:
        """``key`` 只用于内部排查，不进入响应消息。"""
        super().__init__(NOT_FOUND, "文件不存在")
        self.key = key


@runtime_checkable
class Storage(Protocol):
    """对象存储接口；key 为桶内路径，如 ``{tenant_id}/contracts/{id}/original.docx``。"""

    async def put(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> None:
        """写入（覆盖）对象。"""
        ...

    async def get(self, key: str) -> bytes:
        """读取对象；不存在时抛 ``ObjectNotFoundError``。"""
        ...

    async def presign(self, key: str, expires_s: int = 900) -> str:
        """生成限时下载 URL。"""
        ...

    async def delete(self, key: str) -> None:
        """删除对象；不存在时不报错。"""
        ...


class InMemoryStorage:
    """内存实现，供单元测试使用。"""

    def __init__(self) -> None:
        """创建空存储。"""
        self.objects: dict[str, tuple[bytes, str]] = {}

    async def put(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> None:
        """写入（覆盖）对象。"""
        self.objects[key] = (bytes(data), content_type)

    async def get(self, key: str) -> bytes:
        """读取对象。"""
        try:
            return self.objects[key][0]
        except KeyError:
            raise ObjectNotFoundError(key) from None

    async def presign(self, key: str, expires_s: int = 900) -> str:
        """返回 ``memory://`` 伪 URL（含过期时间戳），对象不存在时报错。"""
        if key not in self.objects:
            raise ObjectNotFoundError(key)
        return f"memory://{quote(key)}?expires={int(time.time()) + expires_s}"

    async def delete(self, key: str) -> None:
        """删除对象。"""
        self.objects.pop(key, None)


class S3Storage:
    """S3 / MinIO 实现（aiobotocore，path-style 访问）。"""

    def __init__(
        self,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        region: str = "us-east-1",
    ) -> None:
        """保存连接参数；每次操作创建短连接客户端。"""
        self.endpoint = endpoint
        self.bucket = bucket
        self._access_key = access_key
        self._secret_key = secret_key
        self._region = region
        self._session = get_session()

    def _client(self) -> AbstractAsyncContextManager[Any]:
        from botocore.config import Config  # type: ignore[import-untyped]

        return self._session.create_client(  # type: ignore[no-any-return]
            "s3",
            endpoint_url=self.endpoint,
            aws_access_key_id=self._access_key,
            aws_secret_access_key=self._secret_key,
            region_name=self._region,
            config=Config(s3={"addressing_style": "path"}, signature_version="s3v4"),
        )

    async def put(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> None:
        """写入（覆盖）对象。"""
        async with self._client() as client:
            await client.put_object(
                Bucket=self.bucket, Key=key, Body=data, ContentType=content_type
            )

    async def get(self, key: str) -> bytes:
        """读取对象。"""
        async with self._client() as client:
            try:
                resp = await client.get_object(Bucket=self.bucket, Key=key)
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                    raise ObjectNotFoundError(key) from None
                raise
            async with resp["Body"] as body:
                return bytes(await body.read())

    async def presign(self, key: str, expires_s: int = 900) -> str:
        """生成限时下载 URL。"""
        async with self._client() as client:
            url = await client.generate_presigned_url(
                "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=expires_s
            )
            return str(url)

    async def delete(self, key: str) -> None:
        """删除对象。"""
        async with self._client() as client:
            await client.delete_object(Bucket=self.bucket, Key=key)

    async def ping(self) -> None:
        """检查桶可访问（HeadBucket）。"""
        async with self._client() as client:
            await client.head_bucket(Bucket=self.bucket)


def storage_readiness_check(storage: S3Storage, name: str = "minio") -> ReadinessCheck:
    """供 ``create_base_app`` 使用的对象存储就绪检查。"""
    return ReadinessCheck(name=name, check=storage.ping)
