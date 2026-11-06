import urllib.parse
from app.orchestration import orchestrator
from app.storage import storage
from app.models import OrderResponseData
from app.providers.mock import ProviderException
from app.telemetry import logger

class OrderService:
    async def process_order_request(self, request_id: str, text: str) -> OrderResponseData:
        logger.info("[Service] Початок виконання прикладного сценарію")
        
        extracted = await orchestrator.process_text(text)
        
        if not extracted.is_valid_order or not extracted.address:
            raise ProviderException("invalid_input", "Текст замовлення не містить адреси або є невалідним", retryable=False)
            
        total_price = sum(item.count * item.price_per_item for item in extracted.items)
        
        calculated_change = None
        if extracted.payment_method == "cash" and extracted.cash_change_from:
            calculated_change = max(0.0, extracted.cash_change_from - total_price)

        encoded_address = urllib.parse.quote(extracted.address)
        maps_url = f"https://www.google.com/maps/search/?api=1&query={encoded_address}"
        
        storage.save_order(request_id, text, extracted.address, total_price)
        logger.info("[Service] Детерміновані обчислення та збереження виконано")
        
        return OrderResponseData(
            address=extracted.address,
            customer_name=extracted.customer_name,
            phone=extracted.phone,
            items=extracted.items,
            total_price=total_price,
            payment_method=extracted.payment_method,
            cash_change_from=extracted.cash_change_from,
            calculated_change=calculated_change,
            maps_url=maps_url
        )

order_service = OrderService()
