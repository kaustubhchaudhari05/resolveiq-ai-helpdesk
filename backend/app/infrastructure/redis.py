"""Async Redis client wrapper."""

from redis.asyncio import Redis


class RedisClient:
    def __init__(self, url: str, *, timeout_seconds: float = 5.0) -> None:
        self.client: Redis = Redis.from_url(
            url,
            socket_connect_timeout=timeout_seconds,
            socket_timeout=timeout_seconds,
        )

    async def ping(self) -> None:
        await self.client.ping()

    async def close(self) -> None:
        await self.client.aclose()
