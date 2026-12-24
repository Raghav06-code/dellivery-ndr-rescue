"""Optional OpenAI-compatible JSON fallback; only masked text leaves this module."""
import json
import os
from typing import Any

import httpx

from ..safety import mask_pii


async def parse_with_llm(text: str, *, name: str | None = None, address: str | None = None) -> dict[str, Any]:
    """Return the requested structured fields from masked input, or raise on failure."""
    api_key = os.getenv("LLM_API_KEY", "")
    if not api_key:
        raise RuntimeError("LLM fallback is not configured")
    safe_text = mask_pii(text, name=name, address=address)
    prompt = (
        "Extract only a clear delivery intent from this masked customer message. "
        'Return a JSON object with exactly: intent, day_offset, slot, pincode, landmark, line1. '
        "Use null for unknown fields. Do not infer masked personal information."
    )
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            os.getenv("LLM_API_URL", "https://api.openai.com/v1/chat/completions"),
            headers={"Authorization": f"Bearer {api_key}"},
            json={"model": os.getenv("LLM_MODEL", "gpt-4o-mini"), "temperature": 0,
                  "response_format": {"type": "json_object"},
                  "messages": [{"role": "system", "content": prompt},
                               {"role": "user", "content": safe_text}]},
        )
        response.raise_for_status()
        body = response.json()
    parsed = json.loads(body["choices"][0]["message"]["content"])
    fields = ("intent", "day_offset", "slot", "pincode", "landmark", "line1")
    return {field: parsed.get(field) for field in fields}
