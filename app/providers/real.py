from app.providers.base import BaseLLMProvider
from app.providers.mock import ProviderException
from app.models import StructuredOrderOutput

class RealLLMProvider(BaseLLMProvider):
    async def extract_order_data(self, prompt_text: str) -> StructuredOrderOutput:
        raise ProviderException("not_implemented", "Справжній провайдер буде підключено у ПР15", retryable=False)
