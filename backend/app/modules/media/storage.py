"""Minimal S3-compatible client (Cloudflare R2, SeaweedFS, AWS). The bucket stays private."""

import asyncio
from collections.abc import Callable
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import Settings
from app.core.errors import ServiceUnavailable


class ObjectStorage:
    def __init__(
        self,
        *,
        endpoint: str,
        public_endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        region: str,
        url_ttl: int,
    ) -> None:
        config = Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=3,
            read_timeout=20,
            retries={"max_attempts": 2},
            # Not every S3-compatible server accepts the newer default checksums.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        )

        def client(url: str) -> Any:
            return boto3.session.Session().client(
                "s3",
                endpoint_url=url,
                aws_access_key_id=access_key,
                aws_secret_access_key=secret_key,
                region_name=region,
                config=config,
            )

        self._client = client(endpoint)
        self._signer = client(public_endpoint)  # the host is part of the signature
        self.bucket = bucket
        self.url_ttl = url_ttl

    @classmethod
    def from_settings(
        cls, settings: Settings, *, documents: bool = False
    ) -> "ObjectStorage | None":
        """`documents=True` is the separate bucket for verification evidence."""
        endpoint, bucket = settings.storage_endpoint, settings.storage_bucket
        access, secret = settings.storage_access_key, settings.storage_secret_key
        if not (endpoint and bucket and access and secret):
            return None
        if documents:
            bucket = settings.storage_documents_bucket or f"{bucket}-documents"
        return cls(
            endpoint=endpoint,
            public_endpoint=settings.storage_public_endpoint or endpoint,
            access_key=access.get_secret_value(),
            secret_key=secret.get_secret_value(),
            bucket=bucket,
            region=settings.storage_region,
            url_ttl=settings.storage_url_ttl_seconds,
        )

    async def _call(self, operation: Callable[..., Any], **kwargs: Any) -> Any:
        try:
            return await asyncio.to_thread(operation, **kwargs)
        except (BotoCoreError, ClientError) as exc:
            raise ServiceUnavailable("File storage is unavailable") from exc

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        await self._call(
            self._client.put_object,
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )

    async def get(self, key: str) -> bytes:
        def read() -> bytes:
            response = self._client.get_object(Bucket=self.bucket, Key=key)
            data: bytes = response["Body"].read()
            return data

        result: bytes = await self._call(read)
        return result

    async def delete(self, key: str) -> None:
        await self._call(self._client.delete_object, Bucket=self.bucket, Key=key)

    def url(self, key: str) -> str:
        """Time-limited link. Callers must have authorised access to the object first."""
        result: str = self._signer.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=self.url_ttl
        )
        return result

    async def ensure_bucket(self) -> None:
        try:
            await asyncio.to_thread(self._client.head_bucket, Bucket=self.bucket)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") not in ("404", "NoSuchBucket"):
                raise ServiceUnavailable("File storage refused access to the bucket") from exc
            await self._call(self._client.create_bucket, Bucket=self.bucket)
        except BotoCoreError as exc:
            raise ServiceUnavailable("File storage is unavailable") from exc
