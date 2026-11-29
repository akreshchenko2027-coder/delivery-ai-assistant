import asyncio
import hashlib
import time
import urllib.parse
from dataclasses import dataclass
from typing import Dict, Optional
from app.settings import settings
from app.reliability import geo_breaker
from app.telemetry import log_stage_event


@dataclass
class GeoResult:
    maps_url: Optional[str]
    verified: bool
    degraded: bool
    cached: bool


class GeoVerifier:
    def __init__(self):
        self._cache: Dict[str, str] = {}

    async def verify_and_build_url(self, address: Optional[str], deadline: float) -> GeoResult:
        if not address or not address.strip():
            return GeoResult(maps_url=None, verified=False, degraded=False, cached=False)

        t0 = time.monotonic()
        norm_addr = " ".join(address.strip().lower().split())
        addr_hash = hashlib.sha256(norm_addr.encode("utf-8")).hexdigest()
        fallback_url = f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote(address)}"

        if addr_hash in self._cache:
            log_stage_event(
                stage="geo_verifier",
                event="geo_cache_hit",
                provider="geo_verifier",
                duration_ms=round((time.monotonic() - t0) * 1000, 2),
                status="ok",
                cached=True,
            )
            return GeoResult(maps_url=self._cache[addr_hash], verified=True, degraded=False, cached=True)

        remaining = deadline - time.monotonic()
        if remaining <= 0.3 or not geo_breaker.allow_request():
            log_stage_event(
                stage="geo_verifier",
                event="geo_degraded_skip",
                level="WARNING",
                provider="geo_verifier",
                duration_ms=round((time.monotonic() - t0) * 1000, 2),
                status="degraded",
                kind="dependency_unavailable",
                breaker_state=geo_breaker.state,
            )
            return GeoResult(maps_url=fallback_url, verified=False, degraded=True, cached=False)

        try:
            # Імітація збою додаткового компонента за налаштуванням
            if settings.geo_failure_kind == "timeout":
                await asyncio.sleep(min(remaining + 0.2, 1.0))
                raise TimeoutError("GeoVerifier timeout")
            if settings.geo_failure_kind == "unavailable":
                raise ConnectionError("GeoVerifier service unavailable")

            geo_breaker.record_success()
            self._cache[addr_hash] = fallback_url
            log_stage_event(
                stage="geo_verifier",
                event="geo_verified",
                provider="geo_verifier",
                duration_ms=round((time.monotonic() - t0) * 1000, 2),
                status="ok",
                cached=False,
            )
            return GeoResult(maps_url=fallback_url, verified=True, degraded=False, cached=False)
        except Exception as exc:
            kind = "timeout" if isinstance(exc, TimeoutError) else "dependency_unavailable"
            geo_breaker.record_failure(kind)
            log_stage_event(
                stage="geo_verifier",
                event="geo_failed_degraded",
                level="WARNING",
                provider="geo_verifier",
                duration_ms=round((time.monotonic() - t0) * 1000, 2),
                status="degraded",
                kind=kind,
                breaker_state=geo_breaker.state,
            )
            return GeoResult(maps_url=fallback_url, verified=False, degraded=True, cached=False)

    def reset_cache(self) -> None:
        self._cache.clear()


geo_verifier = GeoVerifier()
