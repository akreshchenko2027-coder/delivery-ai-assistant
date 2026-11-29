from typing import List, Optional, Literal, Dict, Any
from pydantic import BaseModel, ConfigDict, Field


class OrderItemLLM(BaseModel):
    raw_name: str = Field(description="Назва позиції з замовлення")
    count: int = Field(default=1, ge=1, description="Кількість")
    price_per_item: Optional[float] = Field(default=None, ge=0, description="Ціна за одиницю")

    model_config = ConfigDict(extra="forbid")


OrderItem = OrderItemLLM


class ParsedOrderLLM(BaseModel):
    is_valid_order: bool = Field(description="Чи є текст замовленням послуг доставки")
    address: Optional[str] = Field(default=None, description="Адреса доставки або null")
    customer_name: Optional[str] = Field(default=None, description="Ім'я клієнта або null")
    phone: Optional[str] = Field(default=None, description="Номер телефону клієнта або null")
    items: List[OrderItemLLM] = Field(default_factory=list, description="Список замовлених позицій")
    payment_method: Literal["cash", "card", "unknown"] = Field(default="unknown", description="Спосіб оплати")
    cash_change_from: Optional[float] = Field(default=None, description="Купюра для решти")
    missing_fields: List[str] = Field(default_factory=list, description="Перелік полів, яких бракує")

    model_config = ConfigDict(extra="forbid")


StructuredOrderOutput = ParsedOrderLLM


class ParseOrderRequest(BaseModel):
    text: str = Field(..., min_length=3, max_length=2000, description="Текст замовлення від клієнта")
    bypass_cache: bool = Field(default=False, description="Обійти кеш при повторному запиті з інтерфейсу")
    owner_id: str = Field(default="default", max_length=64, description="Ідентифікатор власника даних для ізоляції кешу")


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
    provider_kind: str = "mock"
    cached: bool = False
    geo_verified: bool = True
    checks: Dict[str, bool] = Field(default_factory=lambda: {"schema": True, "domain": True, "anti_hallucination": True})
    edited: bool = False
    order_status: str = "awaiting_confirmation"
    original_data: Optional[Dict[str, Any]] = None


OrderResponseData = ParseOrderResponseData


class PatchOrderRequest(BaseModel):
    address: Optional[str] = Field(default=None, min_length=2, max_length=300)
    customer_name: Optional[str] = Field(default=None, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=30)
    payment_method: Optional[Literal["cash", "card", "unknown"]] = None
    cash_change_from: Optional[float] = Field(default=None, ge=0)
    items: Optional[List[OrderItemLLM]] = None


class ParseOrderResponse(BaseModel):
    request_id: str
    status: str
    data: ParseOrderResponseData


class ErrorDetail(BaseModel):
    kind: str
    message: str
    retryable: bool
    request_id: str
    retry_after_s: Optional[int] = None


class ErrorResponse(BaseModel):
    error: ErrorDetail
