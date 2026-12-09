import os

import httpx

AI_SERVICE_URL = os.getenv("AI_SERVICE_URL", "http://ai-service:8001").rstrip("/")


async def generation_models() -> httpx.Response:
    async with httpx.AsyncClient(timeout=10) as client:
        return await client.get(f"{AI_SERVICE_URL}/api/models")


async def document_request(
    path: str, filename: str, document: bytes, *, timeout: int, model: str | None = None,
    job_id: str | None = None,
) -> httpx.Response:
    async with httpx.AsyncClient(timeout=timeout) as client:
        return await client.post(
            f"{AI_SERVICE_URL}{path}",
            files={"file": (filename, document)},
            data={"model": model} if model else {},
            headers={"X-Generation-Job-Id": job_id} if job_id else None,
        )
