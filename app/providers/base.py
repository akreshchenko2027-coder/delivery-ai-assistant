from abc import ABC, abstractmethod

class BaseLLMProvider(ABC):
    @abstractmethod
    async def generate_parsed_order(self, prompt_text: str, request_id: str) -> dict:
        pass

    async def extract_order_data(self, text: str):
        pass