import time
from typing import Optional
from app.gateway import gateway, GatewayResult
from app.telemetry import log_stage_event
from app.settings import settings


class AIOrchestrator:
    async def process_text(self, text: str, deadline: Optional[float] = None) -> GatewayResult:
        req_deadline = deadline or (time.monotonic() + settings.request_deadline_s)
        t0 = time.monotonic()
        log_stage_event(
            stage="orchestrator",
            event="orchestration_started",
            context_chars=len(text),
        )
        result = await gateway.parse_order(text, deadline=req_deadline)
        log_stage_event(
            stage="orchestrator",
            event="orchestration_completed",
            provider=result.provider,
            provider_kind=result.provider_kind,
            model=result.model,
            duration_ms=round((time.monotonic() - t0) * 1000, 2),
            status="ok",
            fallback=result.fallback_used,
        )
        return result


orchestrator = AIOrchestrator()
