import time
import asyncio
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, Optional
from app.settings import settings
from app.telemetry import log_stage_event

# Види помилок, які свідчать про недоступність інфраструктури і рахуються запобіжником
BREAKER_COUNTED_KINDS = frozenset({"timeout", "provider_unavailable", "rate_limit", "dependency_unavailable"})


@dataclass
class CircuitBreaker:
    name: str
    failure_threshold: int = field(default_factory=lambda: settings.cb_failure_threshold)
    window_s: float = field(default_factory=lambda: settings.cb_window_s)
    recovery_timeout_s: float = field(default_factory=lambda: settings.cb_recovery_timeout_s)
    state: str = "closed"
    failures: Deque[float] = field(default_factory=deque)
    opened_at: Optional[float] = None
    last_transition_iso: Optional[str] = None
    half_open_in_flight: bool = False

    def _prune(self, now: float) -> None:
        cutoff = now - self.window_s
        while self.failures and self.failures[0] < cutoff:
            self.failures.popleft()

    def _transition(self, new_state: str, reason: str) -> None:
        if self.state != new_state:
            self.state = new_state
            self.last_transition_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            log_stage_event(
                stage="circuit_breaker",
                event=f"breaker_{new_state}_{self.name}",
                level="WARNING",
                provider=self.name,
                breaker_state=new_state,
                kind=reason,
            )

    def allow_request(self) -> bool:
        now = time.monotonic()
        if self.state == "closed":
            return True
        if self.state == "open":
            if self.opened_at is not None and (now - self.opened_at) >= self.recovery_timeout_s:
                self._transition("half_open", "recovery_probe")
                self.half_open_in_flight = True
                return True
            return False
        if self.state == "half_open":
            if not self.half_open_in_flight:
                self.half_open_in_flight = True
                return True
            return False
        return True

    def record_success(self) -> None:
        self.half_open_in_flight = False
        if self.state in ("open", "half_open"):
            self.failures.clear()
            self.opened_at = None
            self._transition("closed", "probe_succeeded")

    def record_failure(self, error_kind: str) -> None:
        self.half_open_in_flight = False
        if error_kind not in BREAKER_COUNTED_KINDS:
            return
        now = time.monotonic()
        if self.state == "half_open":
            self.opened_at = now
            self._transition("open", error_kind)
            return
        self._prune(now)
        self.failures.append(now)
        if len(self.failures) >= self.failure_threshold:
            self.opened_at = now
            self._transition("open", error_kind)

    def status_dict(self) -> Dict[str, Optional[str]]:
        # Перевіряємо перехід open -> half_open без виклику моделі
        if self.state == "open" and self.opened_at is not None:
            if (time.monotonic() - self.opened_at) >= self.recovery_timeout_s:
                self._transition("half_open", "recovery_timeout_elapsed")
        return {
            "state": self.state,
            "failures_in_window": len(self.failures),
            "since": self.last_transition_iso,
        }


class SlidingWindowRateLimiter:
    def __init__(self, max_requests: int = None, window_s: float = 60.0):
        self.max_requests = max_requests or settings.user_rate_limit_per_min
        self.window_s = window_s
        self._buckets: Dict[str, Deque[float]] = {}

    def check(self, client_key: str) -> tuple[bool, int]:
        now = time.monotonic()
        bucket = self._buckets.setdefault(client_key, deque())
        cutoff = now - self.window_s
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            retry_after = max(1, int(self.window_s - (now - bucket[0])) + 1)
            return False, retry_after
        bucket.append(now)
        return True, 0

    def reset(self) -> None:
        self._buckets.clear()


class DailyBudgetTracker:
    def __init__(self, daily_limit_usd: float = None):
        self.daily_limit_usd = daily_limit_usd if daily_limit_usd is not None else settings.daily_budget_usd
        self._day_key: str = time.strftime("%Y-%m-%d", time.gmtime())
        self._spent_usd: float = 0.0

    def _rollover_if_needed(self) -> None:
        today = time.strftime("%Y-%m-%d", time.gmtime())
        if today != self._day_key:
            self._day_key = today
            self._spent_usd = 0.0

    def can_spend(self, estimated_cost: float = 0.0005) -> bool:
        self._rollover_if_needed()
        return (self._spent_usd + estimated_cost) <= self.daily_limit_usd

    def record_spend(self, cost_usd: float) -> None:
        self._rollover_if_needed()
        self._spent_usd = round(self._spent_usd + max(0.0, cost_usd), 6)

    @property
    def spent_usd(self) -> float:
        self._rollover_if_needed()
        return self._spent_usd

    def reset(self) -> None:
        self._spent_usd = 0.0


main_breaker = CircuitBreaker(name="llm_main")
fallback_breaker = CircuitBreaker(name="llm_fallback")
geo_breaker = CircuitBreaker(name="geo_verifier")
user_rate_limiter = SlidingWindowRateLimiter()
budget_tracker = DailyBudgetTracker()
llm_semaphore = asyncio.Semaphore(settings.llm_max_concurrency)
