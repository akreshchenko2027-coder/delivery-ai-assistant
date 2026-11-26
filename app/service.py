import urllib.parse
from typing import Optional
from fastapi import HTTPException
from app.orchestration import orchestrator
from app.models import ParseOrderResponseData, PatchOrderRequest
from app.storage import storage
from app.settings import settings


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
        edited: bool = False,
        order_status: str = "awaiting_confirmation",
        original_data: Optional[dict] = None
    ) -> ParseOrderResponseData:
        total_price = round(sum(item.count * (item.price_per_item or 0.0) for item in items), 2)

        calculated_change = None
        if cash_change_from is not None and cash_change_from >= total_price:
            calculated_change = round(cash_change_from - total_price, 2)

        maps_url = None
        if address:
            encoded_addr = urllib.parse.quote(address)
            maps_url = f"https://www.google.com/maps/search/?api=1&query={encoded_addr}"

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
            checks={
                "schema": True,
                "domain": bool(address and items),
                "anti_hallucination": True
            },
            edited=edited,
            order_status=order_status,
            original_data=original_data
        )

    async def process_order_request(
        self,
        request_id: str,
        text: str,
        idempotency_key: Optional[str] = None
    ) -> ParseOrderResponseData:
        if idempotency_key:
            existing = storage.get_by_idempotency_key(idempotency_key)
            if existing:
                return ParseOrderResponseData.model_validate(existing["data"])

        parsed_llm = await orchestrator.process_text(text)
        result_data = self._build_response_data(
            address=parsed_llm.address,
            customer_name=parsed_llm.customer_name,
            phone=parsed_llm.phone,
            items=parsed_llm.items,
            payment_method=parsed_llm.payment_method,
            cash_change_from=parsed_llm.cash_change_from,
            missing_fields=parsed_llm.missing_fields,
            provider_kind=settings.llm_provider
        )

        storage.save_order(request_id, text, result_data.model_dump_json(), idempotency_key=idempotency_key)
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
                detail=[{"loc": ["body", "cash_change_from"], "msg": f"Сума готівки ({new_cash}) менша за вартість замовлення ({total_price})"}]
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
            edited=True,
            order_status=record["order_status"],
            original_data=record["original_data"]
        )

        storage.update_order(request_id, updated.model_dump_json())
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