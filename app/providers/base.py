from abc import ABC, abstractmethod
from app.models import StructuredOrderOutput

class BaseLLMProvider(ABC):
    @abstractmethod
    async def extract_order_data(self, prompt_text: str) -> StructuredOrderOutput:
        pass
