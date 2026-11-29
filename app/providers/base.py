from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional
from app.models import StructuredOrderOutput


@dataclass
class ProviderCallMeta:
    provider: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    cost_estimated: bool = False
    ttft_ms: Optional[float] = None


class BaseLLMProvider(ABC):
    provider_name: str = "base"
    model_name: str = "base-model"

    @abstractmethod
    async def extract_order_data(
        self,
        prompt_text: str,
        timeout_s: float = 6.0,
        connect_timeout_s: float = 2.0,
        stream_idle_timeout_s: float = 3.0,
    ) -> tuple[StructuredOrderOutput, ProviderCallMeta]:
        pass
