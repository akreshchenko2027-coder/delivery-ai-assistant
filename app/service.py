import urllib.parse
from app.orchestration import orchestrate_parse_order, orchestrator
from app.models import ParseOrderResponseData
from app.storage import storage

class OrderService:
    async def process_order_request(self, request_id: str, text: str) -> ParseOrderResponseData:
        parsed_llm = await orchestrate_parse_order(text, request_id)
        
        total_price = sum(item.count * (item.price_per_item or 0.0) for item in parsed_llm.items)
        
        calculated_change = None
        if parsed_llm.cash_change_from and parsed_llm.cash_change_from > total_price:
            calculated_change = round(parsed_llm.cash_change_from - total_price, 2)
            
        maps_url = None
        if parsed_llm.address:
            encoded_addr = urllib.parse.quote(parsed_llm.address)
            maps_url = f"https://www.google.com/maps/search/?api=1&query={encoded_addr}"
            
        result_data = ParseOrderResponseData(
            address=parsed_llm.address,
            customer_name=parsed_llm.customer_name,
            phone=parsed_llm.phone,
            items=parsed_llm.items,
            total_price=total_price,
            payment_method=parsed_llm.payment_method,
            cash_change_from=parsed_llm.cash_change_from,
            calculated_change=calculated_change,
            maps_url=maps_url,
            missing_fields=parsed_llm.missing_fields
        )
        
        if hasattr(storage, "save_order"):
            storage.save_order(request_id, text, result_data.model_dump_json())
        elif hasattr(storage, "save_order_log"):
            storage.save_order_log(request_id, text, result_data.model_dump_json())
            
        return result_data

order_service = OrderService()
process_parse_order = order_service.process_order_request