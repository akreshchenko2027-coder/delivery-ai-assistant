from app.gateway import gateway
from app.telemetry import logger

class AIOrchestrator:
    async def process_text(self, text: str):
        logger.info("[Orchestrator] Формування промпту та перевірка структури JSON")
        raw_result = await gateway.parse_order(text)
        logger.info("[Orchestrator] Перевірка виходу провайдера успішна")
        return raw_result

orchestrator = AIOrchestrator()
