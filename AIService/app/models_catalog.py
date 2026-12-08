import asyncio
from urllib.parse import urlsplit

import httpx
from openai import AsyncOpenAI


def supports_chat(record: dict) -> bool:
    endpoints = record.get("endpoints") or record.get("supported_endpoint_types") or []
    if isinstance(endpoints, str):
        endpoints = endpoints.split(",")
    return "chat_completions" in endpoints


async def available_chat_models(api_key: str, base_url: str) -> list[str]:
    parts = urlsplit(base_url)
    async with AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=7, max_retries=0) as client:
        if parts.hostname not in {"aihubmix.com", "api.aihubmix.com"}:
            account = await client.models.list()
            return sorted({model.id for model in account.data if supports_chat(model.model_dump())})
        async with httpx.AsyncClient(timeout=7) as catalog_client:
            account, catalog = await asyncio.gather(
                client.models.list(),
                catalog_client.get(f"{parts.scheme}://{parts.netloc}/api/v1/models",
                                   params={"types": "llm", "endpoints": "chat_completions"}),
            )
    catalog.raise_for_status()
    account_ids = {model.id for model in account.data}
    return sorted({
        record["model_id"] for record in catalog.json()["data"]
        if record.get("model_id") in account_ids and supports_chat(record)
    })
