from app.providers.mock import MockLLMProvider
from app.providers.real import RealLLMProvider
from app.providers.recorded import RecordedLLMProvider
from app.settings import settings
from app.budget import check_and_update_budget

class LLMGateway:
    def __init__(self):
        self.reload_provider()

    def reload_provider(self):
        if settings.LLM_PROVIDER == "mock":
            self.provider = MockLLMProvider(
                delay_ms=settings.MOCK_DELAY_MS,
                failure_kind=settings.MOCK_FAILURE_KIND
            )
        elif settings.LLM_PROVIDER == "real":
            self.provider = RealLLMProvider()
        elif settings.LLM_PROVIDER == "recorded":
            real_p = RealLLMProvider()
            self.provider = RecordedLLMProvider(mode=settings.RECORD_MODE, fallback_provider=real_p)
        else:
            self.provider = MockLLMProvider()

    async def parse_order(self, prompt_text: str, request_id: str) -> dict:
        res = await self.provider.generate_parsed_order(prompt_text, request_id)
        cost = res.get("cost_usd", 0.0)
        if cost > 0:
            check_and_update_budget(cost)
        return res

gateway = LLMGateway()