import logging
import uuid
from contextvars import ContextVar

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="sys-0000")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [req_id:%(request_id)s] %(name)s: %(message)s"
)

class RequestIdFilter(logging.Filter):
    def filter(self, record):
        record.request_id = request_id_ctx.get()
        return True

logger = logging.getLogger("delivery_ai")
logger.addFilter(RequestIdFilter())

def set_request_id(req_id: str = None) -> str:
    rid = req_id or f"req-{uuid.uuid4().hex[:8]}"
    request_id_ctx.set(rid)
    return rid
