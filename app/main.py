import time
import json
import asyncio
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, Request, Header, status, HTTPException
from fastapi.responses import JSONResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from app.settings import settings
from app.models import (
    ParseOrderRequest,
    ParseOrderResponse,
    PatchOrderRequest,
    ErrorResponse,
    ErrorDetail
)
from app.service import order_service
from app.storage import storage
from app.providers.mock import ProviderException
from app.telemetry import logger, set_request_id

settings.validate_setup()
start_time = time.time()

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(
    title="Extract & Route Order Assistant API",
    version=settings.app_version
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.middleware("http")
async def telemetry_middleware(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID")
    rid = set_request_id(req_id)
    logger.info(f"[Controller] {request.method} {request.url.path}")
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
        "uptime_s": round(time.time() - start_time, 2)
    }


@app.get("/api/ui-config")
async def get_ui_config():
    schema = ParseOrderRequest.model_json_schema()
    text_props = schema.get("properties", {}).get("text", {})
    return {
        "min_length": text_props.get("minLength", 3),
        "max_length": text_props.get("maxLength", 2000),
        "provider": settings.llm_provider,
        "model": settings.llm_model,
        "examples": [
            "Привезіть 2 піци маргарити на Соборну 12, кв 45. Тел 0971234567, готівка з 500 грн.",
            "Замовлення: бургер класичний 1 шт, кола 0.5 на Небесної Сотні 4, оплата карткою."
        ]
    }


@app.get("/", response_class=HTMLResponse)
async def ui_homepage():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return index_file.read_text(encoding="utf-8")
    return "<h1>Файл інтерфейсу не знайдено</h1>"


@app.post("/api/v1/orders/parse", response_model=ParseOrderResponse)
async def parse_order_endpoint(
    payload: ParseOrderRequest,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key")
):
    req_id = set_request_id()
    result_data = await order_service.process_order_request(req_id, payload.text, idempotency_key=idempotency_key)
    return ParseOrderResponse(
        request_id=req_id,
        status="success",
        data=result_data
    )


@app.post("/api/v1/orders/parse/stream")
async def parse_order_stream_endpoint(
    payload: ParseOrderRequest,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key")
):
    req_id = set_request_id()

    async def event_generator():
        yield f"event: stage\ndata: {json.dumps({'stage': 'validating_input', 'label': 'Перевірка вхідного тексту...'}, ensure_ascii=False)}\n\n"
        await asyncio.sleep(0.05)
        yield f"event: stage\ndata: {json.dumps({'stage': 'llm_extraction', 'label': 'Витяг параметрів замовлення...'}, ensure_ascii=False)}\n\n"
        try:
            result_data = await order_service.process_order_request(req_id, payload.text, idempotency_key=idempotency_key)
            yield f"event: stage\ndata: {json.dumps({'stage': 'domain_validation', 'label': 'Перевірка правил та розрахунок суми...'}, ensure_ascii=False)}\n\n"
            await asyncio.sleep(0.05)
            response_payload = ParseOrderResponse(
                request_id=req_id,
                status="success",
                data=result_data
            ).model_dump()
            yield f"event: result\ndata: {json.dumps(response_payload, ensure_ascii=False)}\n\n"
        except ProviderException as exc:
            err_payload = ErrorResponse(
                error=ErrorDetail(
                    kind=exc.kind,
                    message=exc.message,
                    retryable=exc.retryable,
                    request_id=req_id
                )
            ).model_dump()
            yield f"event: error\ndata: {json.dumps(err_payload, ensure_ascii=False)}\n\n"
        except Exception as exc:
            err_payload = ErrorResponse(
                error=ErrorDetail(
                    kind="invalid_output",
                    message=str(exc),
                    retryable=True,
                    request_id=req_id
                )
            ).model_dump()
            yield f"event: error\ndata: {json.dumps(err_payload, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.get("/api/v1/orders")
async def list_orders_endpoint():
    return {"items": storage.list_orders(limit=15)}


@app.get("/api/v1/orders/{request_id}", response_model=ParseOrderResponse)
async def get_order_endpoint(request_id: str):
    record = storage.get_order(request_id)
    if not record:
        raise HTTPException(status_code=404, detail="Замовлення не знайдено")
    data = record["data"]
    data["order_status"] = record["order_status"]
    data["edited"] = record["edited"]
    data["original_data"] = record["original_data"]
    return ParseOrderResponse(
        request_id=request_id,
        status="success",
        data=data
    )


@app.patch("/api/v1/orders/{request_id}", response_model=ParseOrderResponse)
async def patch_order_endpoint(request_id: str, payload: PatchOrderRequest):
    updated_data = order_service.patch_order(request_id, payload)
    return ParseOrderResponse(
        request_id=request_id,
        status="success",
        data=updated_data
    )


@app.post("/api/v1/orders/{request_id}/confirm", response_model=ParseOrderResponse)
async def confirm_order_endpoint(request_id: str):
    confirmed_data = order_service.confirm_order(request_id)
    return ParseOrderResponse(
        request_id=request_id,
        status="confirmed",
        data=confirmed_data
    )


@app.exception_handler(ProviderException)
async def provider_exception_handler(request: Request, exc: ProviderException):
    req_id = set_request_id()
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE if exc.retryable else status.HTTP_400_BAD_REQUEST
    headers = {}
    if exc.kind == "rate_limit":
        status_code = status.HTTP_429_TOO_MANY_REQUESTS
        headers["Retry-After"] = "10"

    logger.warning(f"[Controller] Error {exc.kind}: {exc.message}")

    return JSONResponse(
        status_code=status_code,
        headers=headers,
        content=ErrorResponse(
            error=ErrorDetail(
                kind=exc.kind,
                message=exc.message,
                retryable=exc.retryable,
                request_id=req_id
            )
        ).model_dump()
    )