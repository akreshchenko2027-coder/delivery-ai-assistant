import time
import json
import asyncio
import secrets
from pathlib import Path
from typing import Optional, Dict, Tuple
from fastapi import FastAPI, Request, Header, Depends, status, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from app.settings import settings
from app.models import (
    ParseOrderRequest,
    ParseOrderResponse,
    PatchOrderRequest,
    ErrorResponse,
    ErrorDetail,
)
from app.service import order_service
from app.storage import storage
from app.providers.mock import ProviderException
from app.reliability import (
    main_breaker,
    fallback_breaker,
    geo_breaker,
    user_rate_limiter,
    budget_tracker,
)
from app.telemetry import logger, set_request_id, get_request_id, log_stage_event

settings.validate_setup()
start_time = time.time()

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(
    title="Extract & Route Order Assistant API",
    version=settings.app_version,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Content-Type", "Idempotency-Key", "X-Demo-Token", "Authorization", "X-Request-ID", "X-User-Id"],
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

ERROR_CATALOG: Dict[str, Tuple[int, bool, Optional[int], str]] = {
    "validation_error": (status.HTTP_422_UNPROCESSABLE_ENTITY, False, None, "Некоректні вхідні дані замовлення. Перевірте текст."),
    "user_rate_limit": (status.HTTP_429_TOO_MANY_REQUESTS, True, 10, "Забагато запитів. Зачекайте перед наступною спробою."),
    "budget_exceeded": (status.HTTP_429_TOO_MANY_REQUESTS, False, 3600, "Вичерпано денний ліміт витрат АІ-асистента."),
    "rate_limit": (status.HTTP_429_TOO_MANY_REQUESTS, True, 5, "Сервіс розпізнавання перевантажений. Спробуйте ще раз."),
    "timeout": (status.HTTP_504_GATEWAY_TIMEOUT, True, None, "Час очікування відповіді від моделі вичерпано."),
    "provider_unavailable": (status.HTTP_503_SERVICE_UNAVAILABLE, True, 15, "АІ-сервіс тимчасово недоступний."),
    "invalid_output": (status.HTTP_502_BAD_GATEWAY, True, None, "Модель повернула некоректну структуру замовлення."),
    "auth": (status.HTTP_502_BAD_GATEWAY, False, None, "Помилка налаштування доступу до АІ-сервісу."),
    "dependency_unavailable": (status.HTTP_503_SERVICE_UNAVAILABLE, True, 10, "Допоміжний сервіс перевірки адреси тимчасово недоступний."),
    "storage_error": (status.HTTP_503_SERVICE_UNAVAILABLE, True, 5, "Помилка збереження замовлення в базу даних."),
    "internal": (status.HTTP_500_INTERNAL_SERVER_ERROR, False, None, "Внутрішня помилка сервера. Зверніться до підтримки з ID запиту."),
}


def build_error_response(kind: str, request_id: str, custom_message: Optional[str] = None, retry_after_s: Optional[int] = None) -> tuple[int, dict, ErrorResponse]:
    if kind not in ERROR_CATALOG:
        kind = "internal"
    http_status, retryable, default_ra, default_msg = ERROR_CATALOG[kind]
    ra = retry_after_s if retry_after_s is not None else default_ra
    headers = {"X-Request-ID": request_id}
    if ra is not None:
        headers["Retry-After"] = str(ra)
    body = ErrorResponse(
        error=ErrorDetail(
            kind=kind,
            message=custom_message or default_msg,
            retryable=retryable,
            request_id=request_id,
            retry_after_s=ra,
        )
    )
    return http_status, headers, body


def require_demo_access(
    x_demo_token: Optional[str] = Header(default=None, alias="X-Demo-Token"),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
) -> None:
    expected = settings.demo_token.get_secret_value().strip()
    if not expected:
        return
    provided = (x_demo_token or "").strip()
    if not provided and authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()
    if not provided or not secrets.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Невірний або відсутній токен доступу до АІ-маршрутів.",
        )


@app.middleware("http")
async def telemetry_middleware(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID")
    rid = set_request_id(req_id)
    t0 = time.monotonic()
    log_stage_event(stage="http_in", event=f"{request.method} {request.url.path}")
    response = await call_next(request)
    response.headers["X-Request-ID"] = rid
    log_stage_event(
        stage="http_out",
        event=f"{request.method} {request.url.path}",
        status=str(response.status_code),
        duration_ms=round((time.monotonic() - t0) * 1000, 2),
    )
    return response


@app.get("/health")
async def health_check():
    main_cb = main_breaker.status_dict()
    fb_cb = fallback_breaker.status_dict()
    geo_cb = geo_breaker.status_dict()
    storage_ok = storage.is_healthy()
    overall = "ok" if (storage_ok and main_cb["state"] != "open") else "degraded"
    return {
        "status": overall,
        "version": settings.app_version,
        "commit": settings.git_commit,
        "prompt_version": settings.prompt_version,
        "ai_enabled": settings.ai_enabled,
        "provider": {
            "name": settings.llm_provider,
            "model": settings.llm_model,
            "breaker": main_cb["state"],
            "since": main_cb["since"],
        },
        "fallback_provider": {
            "name": settings.llm_fallback_provider,
            "model": settings.llm_fallback_model,
            "breaker": fb_cb["state"],
            "since": fb_cb["since"],
        },
        "dependencies": {
            "geo_verifier": geo_cb,
            "storage": "ok" if storage_ok else "error",
        },
        "budget": {
            "spent_usd": budget_tracker.spent_usd,
            "daily_limit_usd": budget_tracker.daily_limit_usd,
        },
        "mode": "mock" if settings.llm_provider == "mock" else "real",
        "storage": "ok" if storage_ok else "error",
        "uptime_s": round(time.time() - start_time, 2),
    }


@app.get("/version")
async def version_info():
    return {
        "version": settings.app_version,
        "commit": settings.git_commit,
        "environment": settings.environment,
        "provider": settings.llm_provider,
        "model": settings.llm_model,
        "prompt_version": settings.prompt_version,
        "schema_version": settings.schema_version,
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
        "ai_enabled": settings.ai_enabled,
        "auth_required": bool(settings.demo_token.get_secret_value().strip()),
        "examples": [
            "Привезіть 2 піци маргарити на Соборну 12, кв 45. Тел 0971234567, готівка з 500 грн.",
            "Замовлення: бургер класичний 1 шт, кола 0.5 на Небесної Сотні 4, оплата карткою.",
        ],
    }


@app.get("/", response_class=HTMLResponse)
async def ui_homepage():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return index_file.read_text(encoding="utf-8")
    return "<h1>Файл інтерфейсу не знайдено</h1>"


def _check_user_rate_limit(request: Request) -> None:
    client_ip = request.client.host if request.client else "local"
    allowed, retry_after = user_rate_limiter.check(client_ip)
    if not allowed:
        raise ProviderException(
            "user_rate_limit",
            "Перевищено ліміт запитів користувача за хвилину",
            retryable=True,
            retry_after_s=retry_after,
        )


@app.post("/api/v1/orders/parse", response_model=ParseOrderResponse, dependencies=[Depends(require_demo_access)])
async def parse_order_endpoint(
    request: Request,
    payload: ParseOrderRequest,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    req_id = get_request_id()
    _check_user_rate_limit(request)
    result_data = await order_service.process_order_request(
        req_id,
        payload.text,
        idempotency_key=idempotency_key,
        bypass_cache=payload.bypass_cache,
        owner_id=payload.owner_id,
    )
    return ParseOrderResponse(
        request_id=req_id,
        status="success",
        data=result_data,
    )


@app.post("/api/v1/orders/parse/stream", dependencies=[Depends(require_demo_access)])
async def parse_order_stream_endpoint(
    request: Request,
    payload: ParseOrderRequest,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    req_id = get_request_id()

    async def event_generator():
        set_request_id(req_id)
        try:
            _check_user_rate_limit(request)
            yield f"event: stage\ndata: {json.dumps({'stage': 'validating_input', 'label': 'Перевірка вхідного тексту...'}, ensure_ascii=False)}\n\n"
            await asyncio.sleep(0.02)
            yield f"event: stage\ndata: {json.dumps({'stage': 'llm_extraction', 'label': 'Витяг параметрів замовлення...'}, ensure_ascii=False)}\n\n"
            result_data = await order_service.process_order_request(
                req_id,
                payload.text,
                idempotency_key=idempotency_key,
                bypass_cache=payload.bypass_cache,
                owner_id=payload.owner_id,
            )
            yield f"event: stage\ndata: {json.dumps({'stage': 'domain_validation', 'label': 'Перевірка правил та розрахунок суми...'}, ensure_ascii=False)}\n\n"
            await asyncio.sleep(0.02)
            response_payload = ParseOrderResponse(
                request_id=req_id,
                status="success",
                data=result_data,
            ).model_dump()
            yield f"event: result\ndata: {json.dumps(response_payload, ensure_ascii=False)}\n\n"
        except ProviderException as exc:
            _, _, err_body = build_error_response(exc.kind, req_id, exc.message, exc.retry_after_s)
            yield f"event: error\ndata: {json.dumps(err_body.model_dump(), ensure_ascii=False)}\n\n"
        except Exception:
            logger.exception("Unhandled error in SSE stream")
            _, _, err_body = build_error_response("internal", req_id)
            yield f"event: error\ndata: {json.dumps(err_body.model_dump(), ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/v1/orders", dependencies=[Depends(require_demo_access)])
async def list_orders_endpoint():
    return {"items": storage.list_orders(limit=15)}


@app.get("/api/v1/orders/{request_id}", response_model=ParseOrderResponse, dependencies=[Depends(require_demo_access)])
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
        data=data,
    )


@app.patch("/api/v1/orders/{request_id}", response_model=ParseOrderResponse, dependencies=[Depends(require_demo_access)])
async def patch_order_endpoint(request_id: str, payload: PatchOrderRequest):
    updated_data = order_service.patch_order(request_id, payload)
    return ParseOrderResponse(
        request_id=request_id,
        status="success",
        data=updated_data,
    )


@app.post("/api/v1/orders/{request_id}/confirm", response_model=ParseOrderResponse, dependencies=[Depends(require_demo_access)])
async def confirm_order_endpoint(request_id: str):
    confirmed_data = order_service.confirm_order(request_id)
    return ParseOrderResponse(
        request_id=request_id,
        status="confirmed",
        data=confirmed_data,
    )


@app.exception_handler(ProviderException)
async def provider_exception_handler(request: Request, exc: ProviderException):
    req_id = get_request_id()
    http_status, headers, err_body = build_error_response(exc.kind, req_id, exc.message, exc.retry_after_s)
    log_stage_event(
        stage="error_handler",
        event="handled_provider_error",
        level="WARNING",
        status=str(http_status),
        kind=err_body.error.kind,
        retryable=err_body.error.retryable,
    )
    return JSONResponse(
        status_code=http_status,
        headers=headers,
        content=err_body.model_dump(),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    req_id = get_request_id()
    logger.exception("Unhandled internal server exception")
    http_status, headers, err_body = build_error_response("internal", req_id)
    return JSONResponse(
        status_code=http_status,
        headers=headers,
        content=err_body.model_dump(),
    )
