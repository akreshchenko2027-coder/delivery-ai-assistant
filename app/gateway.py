from app.settings import settings
from app.providers.base import BaseLLMProvider
from app.providers.mock import MockLLMProvider
from app.providers.real import RealLLMProvider
from app.telemetry import logger


class LLMGateway:
    def __init__(self):
        if settings.llm_provider == "mock":
            self.provider: BaseLLMProvider = MockLLMProvider(
                delay_ms=settings.mock_delay_ms,
                failure_kind=settings.mock_failure_kind
            )
        else:
            self.provider: BaseLLMProvider = RealLLMProvider()

    async def parse_order(self, text: str):
        logger.info(f"[Gateway] Делегування запиту провайдеру '{settings.llm_provider}'")
        return await self.provider.extract_order_data(text)


gateway = LLMGateway()