import pytest
from app.service import order_service

@pytest.mark.asyncio
async def test_order_service_direct_call():
    result = await order_service.process_order_request("test-req-001", "Соборна 12, 2 піци")
    assert result.address == "Соборна 12, кв 45"
    assert result.total_price == 345.0
    assert result.calculated_change == 155.0
