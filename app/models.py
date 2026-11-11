from typing import List, Optional, Literal
from pydantic import BaseModel, ConfigDict, Field

class OrderItemLLM(BaseModel):
    raw_name: str = Field(description="Назва позиції з замовлення")
    count: int = Field(default=1, description="Кількість")
    price_per_item: Optional[float] = Field(default=None, description="Ціна за одиницю, якщо вказана")

    model_config = ConfigDict(extra="forbid")

OrderItem = OrderItemLLM

class ParsedOrderLLM(BaseModel):
    is_valid_order: bool = Field(description="Чи є текст замовленням послуг доставки")
    address: Optional[str] = Field(default=None, description="Адреса доставки або null якщо відсутня")
    customer_name: Optional[str] = Field(default=None, description="Ім'я клієнта або null")
    phone: Optional[str] = Field(default=None, description="Номер телефону клієнта або null")
    items: List[OrderItemLLM] = Field(default_factory=list, description="Список замовлених позицій")
    payment_method: Literal["cash", "card", "unknown"] = Field(default="unknown", description="Спосіб оплати")
    cash_change_from: Optional[float] = Field(default=None, description="Купюра для решти, якщо вказано")
    missing_fields: List[str] = Field(default_factory=list, description="Перелік обов'язкових полів, яких бракує")

    model_config = ConfigDict(extra="forbid")

StructuredOrderOutput = ParsedOrderLLM

class ParseOrderRequest(BaseModel):
    text: str

class ParseOrderResponseData(BaseModel):
    address: Optional[str]
    customer_name: Optional[str]
    phone: Optional[str]
    items: List[OrderItemLLM]
    total_price: float
    payment_method: str
    cash_change_from: Optional[float]
    calculated_change: Optional[float]
    maps_url: Optional[str]
    missing_fields: List[str]

OrderResponseData = ParseOrderResponseData

class ParseOrderResponse(BaseModel):
    request_id: str
    status: str
    data: ParseOrderResponseData

class ErrorDetail(BaseModel):
    kind: str
    message: str
    retryable: bool
    request_id: str

class ErrorResponse(BaseModel):
    error: ErrorDetail