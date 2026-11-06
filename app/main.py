import time
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse, HTMLResponse
from app.settings import settings
from app.models import ParseOrderRequest, ParseOrderResponse, ErrorResponse, ErrorDetail
from app.service import order_service
from app.storage import storage
from app.providers.mock import ProviderException
from app.telemetry import logger, set_request_id

settings.validate_setup()
start_time = time.time()

app = FastAPI(
    title="Extract & Route Order Assistant API",
    version=settings.app_version
)

@app.middleware("http")
async def telemetry_middleware(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID")
    rid = set_request_id(req_id)
    logger.info(f"[Controller] Прийнято {request.method} {request.url.path}")
    response = await call_next(request)
    response.headers["X-Request-ID"] = rid
    return response

@app.get("/health")
async def health_check():
    return {
        "status": "ok",
        "version": settings.app_version,
        "provider": settings.llm_provider,
        "model": settings.llm_model,
        "mode": "mock" if settings.llm_provider == "mock" else "real",
        "storage": "ok" if storage.is_healthy() else "error",
        "extra": {"index": "not_loaded (planned PR16)"},
        "uptime_s": round(time.time() - start_time, 2)
    }

@app.get("/", response_class=HTMLResponse)
async def ui_homepage():
    return """
    <!DOCTYPE html>
    <html>
    <head><title>AI Order Assistant Demo</title></head>
    <body style="font-family: sans-serif; padding: 20px;">
      <h2>AI-помічник доставки (Demo Interface - ПР14)</h2>
      <textarea id="text" rows="4" cols="50">Привезіть 2 піци маргарити на Соборну 12, кв 45. Тел 0971234567</textarea><br><br>
      <button onclick="send()">Обробити замовлення</button>
      <h3>Результат:</h3>
      <pre id="out"></pre>
      <script>
        async function send() {
          const res = await fetch('/api/v1/orders/parse', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({text: document.getElementById('text').value})
          });
          document.getElementById('out').innerText = JSON.stringify(await res.json(), null, 2);
        }
      </script>
    </body>
    </html>
    """

@app.post("/api/v1/orders/parse", response_model=ParseOrderResponse)
async def parse_order_endpoint(payload: ParseOrderRequest):
    req_id = set_request_id()
    result_data = await order_service.process_order_request(req_id, payload.text)
    return ParseOrderResponse(
        request_id=req_id,
        status="success",
        data=result_data
    )

@app.exception_handler(ProviderException)
async def provider_exception_handler(request: Request, exc: ProviderException):
    req_id = set_request_id()
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE if exc.retryable else status.HTTP_400_BAD_REQUEST
    if exc.kind == "rate_limit":
        status_code = status.HTTP_429_TOO_MANY_REQUESTS
        
    logger.warning(f"[Controller] Контрольована помилка: {exc.kind} - {exc.message}")
    
    return JSONResponse(
        status_code=status_code,
        content=ErrorResponse(
            error=ErrorDetail(
                kind=exc.kind,
                message=exc.message,
                retryable=exc.retryable,
                request_id=req_id
            )
        ).model_dump()
    )
