from typing import List, Optional
from pydantic import BaseModel, Field

class OrderItem(BaseModel):
    raw_name: str
    count: int = 1
    price_per_item: float = 0.0

class StructuredOrderOutput(BaseModel):
    address: str
    customer_name: Optional[str] = None
    phone: Optional[str] = None
    items: List[OrderItem] = Field(default_factory=list)
    payment_method: str = "cash"
    cash_change_from: Optional[float] = None
    is_valid_order: bool = True

class ParseOrderRequest(BaseModel):
    text: str = Field(..., min_length=3, max_length=1000)

class OrderResponseData(BaseModel):
    address: str
    customer_name: Optional[str]
    phone: Optional[str]
    items: List[OrderItem]
    total_price: float
    payment_method: str
    cash_change_from: Optional[float]
    calculated_change: Optional[float]
    maps_url: str

class ParseOrderResponse(BaseModel):
    request_id: str
    status: str = "success"
    data: OrderResponseData

class ErrorDetail(BaseModel):
    kind: str
    message: str
    retryable: bool
    request_id: str

class ErrorResponse(BaseModel):
    error: ErrorDetail
