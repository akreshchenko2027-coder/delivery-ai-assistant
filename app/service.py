import sqlite3
import time
from typing import Optional
from fastapi import HTTPException
from app.orchestration import orchestrator
from app.models import ParseOrderResponseData, PatchOrderRequest
from app.storage import storage
from app.settings import settings
from app.cache import order_cache
from app.geo import geo_verifier
from app.providers.mock import ProviderException
from app.telemetry import log_stage_event


class OrderService:
    def _build_response_data(
        self,
        address: Optional[str],
        customer_name: Optional[str],
        phone: Optional[str],
        items: list,
        payment_method: str,
        cash_change_from: Optional[float],
        missing_fields: list,
        provider_kind: str,
        maps_url: Optional[str] = None,
        geo_verified: bool = True,
        cached: bool = False,
        edited: bool = False,
        order_status: str = "awaiting_confirmation",
        original_data: Optional[dict] = None,
    ) -> ParseOrderResponseData:
        total_price = round(sum(item.count * (item.price_per_item or 0.0) for item in items), 2)

        calculated_change = None
        if cash_change_from is not None and cash_change_from >= total_price:
            calculated_change = round(cash_change_from - total_price, 2)

        computed_missing = list(missing_fields)
        if not address and "address" not in computed_missing:
            computed_missing.append("address")
        if not items and "items" not in computed_missing:
            computed_missing.append("items")

        return ParseOrderResponseData(
            address=address,
            customer_name=customer_name,
            phone=phone,
            items=items,
            total_price=total_price,
            payment_method=payment_method,
            cash_change_from=cash_change_from,
            calculated_change=calculated_change,
            maps_url=maps_url,
            missing_fields=computed_missing,
            provider_kind=provider_kind,
            cached=cached,
            geo_verified=geo_verified,
            checks={
                "schema": True,
                "domain": bool(address and items),
                "anti_hallucination": True,
            },
            edited=edited,
            order_status=order_status,
            original_data=original_data,
        )

    async def process_order_request(
        self,
        request_id: str,
        text: str,
        idempotency_key: Optional[str] = None,
        bypass_cache: bool = False,
        owner_id: str = "default",
    ) -> ParseOrderResponseData:
        req_deadline = time.monotonic() + settings.request_deadline_s

        # 1. Перевірка ключа ідемпотентності (захист від повторного запису при ретраях клієнта)
        if idempotency_key:
            try:
                existing = storage.get_by_idempotency_key(idempotency_key)
                if existing:
                    log_stage_event(stage="idempotency", event="idempotency_hit", status="ok", cached=True)
                    return ParseOrderResponseData.model_validate(existing["data"])
            except sqlite3.Error:
                raise ProviderException("storage_error", "Помилка читання сховища ідемпотентності", retryable=True)

        # 2. Перевірка кешу результатів (з урахуванням моделі, версій промпта/схеми та owner_id)
        cache_key = order_cache.build_key(
            text=text,
            model=settings.llm_model,
            prompt_version=settings.prompt_version,
            schema_version=settings.schema_version,
            temperature=0.0,
            owner_id=owner_id,
        )
        if not bypass_cache:
            cached_dict = order_cache.get(cache_key)
            if cached_dict is not None:
                cached_data = ParseOrderResponseData.model_validate(cached_dict)
                cached_data.cached = True
                cached_data.provider_kind = "cache"
                log_stage_event(
                    stage="cache",
                    event="order_cache_hit",
                    provider="cache",
                    provider_kind="cache",
                    model=settings.llm_model,
                    prompt_version=settings.prompt_version,
                    schema_version=settings.schema_version,
                    duration_ms=0.1,
                    status="ok",
                    cached=True,
                    cost_usd=0.0,
                    context_chars=len(text),
                )
                try:
                    storage.save_order(request_id, text, cached_data.model_dump_json(), idempotency_key=idempotency_key)
                except sqlite3.Error:
                    raise ProviderException("storage_error", "Помилка збереження замовлення в БД", retryable=True)
                return cached_data
        else:
            log_stage_event(stage="cache", event="order_cache_bypassed", status="ok", cached=False)

        # 3. Виклик оркестратора / шлюзу моделі з передачею залишку спільного дедлайну
        gw_result = await orchestrator.process_text(text, deadline=req_deadline)
        parsed_llm = gw_result.output

        # 4. Додатковий компонент (геоперевірка адреси) отримує залишок дедлайну
        geo_res = await geo_verifier.verify_and_build_url(parsed_llm.address, deadline=req_deadline)

        final_provider_kind = gw_result.provider_kind
        if geo_res.degraded and final_provider_kind in ("main", "mock"):
            final_provider_kind = "degraded"

        result_data = self._build_response_data(
            address=parsed_llm.address,
            customer_name=parsed_llm.customer_name,
            phone=parsed_llm.phone,
            items=parsed_llm.items,
            payment_method=parsed_llm.payment_method,
            cash_change_from=parsed_llm.cash_change_from,
            missing_fields=parsed_llm.missing_fields,
            provider_kind=final_provider_kind,
            maps_url=geo_res.maps_url,
            geo_verified=geo_res.verified,
            cached=False,
        )

        # 5. Збереження у сховище та запис у кеш (помилки туди не потрапляють)
        try:
            storage.save_order(request_id, text, result_data.model_dump_json(), idempotency_key=idempotency_key)
        except sqlite3.Error:
            raise ProviderException("storage_error", "Помилка збереження замовлення в базу даних", retryable=True)

        if gw_result.provider_kind in ("main", "mock", "fallback") and not geo_res.degraded:
            order_cache.set(cache_key, result_data.model_dump(), owner_id=owner_id, order_id=request_id)

        return result_data

    def patch_order(self, request_id: str, patch: PatchOrderRequest) -> ParseOrderResponseData:
        record = storage.get_order(request_id)
        if not record:
            raise HTTPException(status_code=404, detail="Замовлення не знайдено")

        if record["order_status"] == "confirmed":
            raise HTTPException(status_code=409, detail="Підтверджене замовлення не можна редагувати")

        current = ParseOrderResponseData.model_validate(record["data"])

        new_address = patch.address if patch.address is not None else current.address
        new_customer = patch.customer_name if patch.customer_name is not None else current.customer_name
        new_phone = patch.phone if patch.phone is not None else current.phone
        new_payment = patch.payment_method if patch.payment_method is not None else current.payment_method
        new_cash = patch.cash_change_from if patch.cash_change_from is not None else current.cash_change_from
        new_items = patch.items if patch.items is not None else current.items

        if not new_address or not new_address.strip():
            raise HTTPException(status_code=422, detail=[{"loc": ["body", "address"], "msg": "Адреса доставки обов'язкова"}])

        total_price = round(sum(i.count * (i.price_per_item or 0.0) for i in new_items), 2)
        if new_payment == "cash" and new_cash is not None and new_cash < total_price:
            raise HTTPException(
                status_code=422,
                detail=[{"loc": ["body", "cash_change_from"], "msg": f"Сума готівки ({new_cash}) менша за вартість замовлення ({total_price})"}],
            )

        updated = self._build_response_data(
            address=new_address,
            customer_name=new_customer,
            phone=new_phone,
            items=new_items,
            payment_method=new_payment,
            cash_change_from=new_cash,
            missing_fields=[],
            provider_kind=current.provider_kind,
            maps_url=current.maps_url,
            geo_verified=current.geo_verified,
            cached=False,
            edited=True,
            order_status=record["order_status"],
            original_data=record["original_data"],
        )

        storage.update_order(request_id, updated.model_dump_json())
        # Інвалідація кешу при зміні даних замовлення
        order_cache.invalidate_by_order_id(request_id)
        return updated

    def confirm_order(self, request_id: str) -> ParseOrderResponseData:
        record = storage.get_order(request_id)
        if not record:
            raise HTTPException(status_code=404, detail="Замовлення не знайдено")

        current = ParseOrderResponseData.model_validate(record["data"])
        if record["order_status"] == "confirmed":
            return current

        if not current.address or not current.items:
            raise HTTPException(status_code=422, detail="Неможливо підтвердити замовлення без адреси або позицій")

        confirmed_record = storage.confirm_order(request_id)
        confirmed_data = ParseOrderResponseData.model_validate(confirmed_record["data"])
        confirmed_data.order_status = "confirmed"
        confirmed_data.edited = confirmed_record["edited"]
        confirmed_data.original_data = confirmed_record["original_data"]
        storage.update_order(request_id, confirmed_data.model_dump_json())
        return confirmed_data


order_service = OrderService()
process_parse_order = order_service.process_order_request
