import json
import httpx
from app.providers.base import BaseLLMProvider
from app.models import ParsedOrderLLM
from app.settings import settings

class RealLLMProvider(BaseLLMProvider):
    def __init__(self):
        self.base_url = settings.LLM_BASE_URL.rstrip('/')
        self.api_key = settings.LLM_API_KEY
        self.model = settings.LLM_MODEL

    async def generate_parsed_order(self, prompt_text: str, request_id: str) -> dict:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        
        payload = {
            "model": self.model,
            "messages": [
                {"role": "user", "content": prompt_text}
            ],
            "temperature": 0.0,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "ParsedOrderLLM",
                    "strict": True,
                    "schema": ParsedOrderLLM.model_json_schema()
                }
            }
        }

        async with httpx.AsyncClient(timeout=settings.LLM_TIMEOUT_S) as client:
            try:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload
                )
                if response.status_code == 401:
                    raise RuntimeError("auth_error")
                elif response.status_code == 429:
                    raise RuntimeError("rate_limit")
                elif response.status_code >= 500:
                    raise RuntimeError("provider_unavailable")
                
                response.raise_for_status()
                data = response.json()
                content = data["choices"][0]["message"]["content"]
                usage = data.get("usage", {})
                
                return {
                    "raw_text": content,
                    "model": self.model,
                    "prompt_tokens": usage.get("prompt_tokens", 0),
                    "completion_tokens": usage.get("completion_tokens", 0),
                    "cost_usd": 0.00004
                }
            except httpx.TimeoutException:
                raise RuntimeError("timeout")
            except httpx.RequestError:
                raise RuntimeError("provider_unavailable")