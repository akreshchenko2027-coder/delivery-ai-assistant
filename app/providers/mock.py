import asyncio
import random
import re
import time
from typing import Optional
from app.providers.base import BaseLLMProvider, ProviderCallMeta
from app.models import StructuredOrderOutput, OrderItem
from app.settings import settings


class ProviderException(Exception):
    def __init__(
        self,
        kind: str,
        message: str,
        retryable: bool = False,
        retry_after_s: Optional[int] = None,
    ):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retryable = retryable
        self.retry_after_s = retry_after_s


_MENU_PRICES: dict[str, float] = {
    "піц": 150.0,
    "маргарит": 150.0,
    "пеперон": 175.0,
    "бургер": 140.0,
    "кол": 45.0,
    "вод": 25.0,
    "рол": 220.0,
    "картопл": 75.0,
    "фрі": 75.0,
    "нагетс": 110.0,
    "суш": 230.0,
    "шаурм": 135.0,
    "салат": 120.0,
    "кав": 55.0,
    "лат": 65.0,
    "ча": 40.0,
    "десерт": 90.0,
}

_GREETINGS_OR_FILLERS = {
    "привіт", "вітаю", "добрий", "доброго", "день", "ранок", "вечір", "вечора",
    "ок", "okay", "дякую", "спасибі", "будь", "ласка", "мені", "хочу", "візьму",
    "замовлення", "замовте", "привезіть", "доставте", "тест", "перевірка", "звуть",
}

_FAKE_PLACES = {
    "марс", "планета марс", "на планету марс", "місяць", "юпітер", "венера",
    "галактика", "космос", "ніде", "невідомо",
}

_STOP_AFTER_ADDRESS = (
    r"(?=$|[,;\n]|\s+(?:оплата|оплати|оплатою|картк|готівк|тел\.?|телефон|номер|клієнт|ім'?я|замовник|звуть|решта|купюр|квартира|кв\.?)\b)"
)


def _max_1_or_2_edits(a: str, b: str, max_dist: int = 2) -> bool:
    if abs(len(a) - len(b)) > max_dist:
        return False
    if a == b:
        return True
    dp = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        prev = dp[0]
        dp[0] = i
        for j, cb in enumerate(b, start=1):
            temp = dp[j]
            cost = 0 if ca == cb else 1
            dp[j] = min(dp[j] + 1, dp[j - 1] + 1, prev + cost)
            prev = temp
    return dp[-1] <= max_dist


def _extract_payment(text_low: str) -> tuple[str, Optional[float]]:
    payment_method = "unknown"

    card_roots = ("карт", "card", "онлайн", "безготів", "pay", "моно", "приват")
    cash_roots = ("готів", "cash", "решт", "купюр")

    has_card = any(w in text_low for w in card_roots)
    has_cash = any(w in text_low for w in cash_roots)

    if has_cash and not has_card:
        payment_method = "cash"
    elif has_card and not has_cash:
        payment_method = "card"
    elif has_card and has_cash:
        idx_card = max(text_low.rfind(w) for w in card_roots)
        idx_cash = max(text_low.rfind(w) for w in cash_roots)
        payment_method = "cash" if idx_cash > idx_card else "card"
    else:
        tokens = re.findall(r"[а-яіїєґa-z']{4,}", text_low)
        card_targets = ("карткою", "картка", "картку", "картою", "безготівка", "онлайн")
        cash_targets = ("готівкою", "готівка", "готівку", "решта", "купюра")

        cash_match = any(_max_1_or_2_edits(tok, tgt, max_dist=2) for tok in tokens for tgt in cash_targets)
        card_match = any(_max_1_or_2_edits(tok, tgt, max_dist=2) for tok in tokens for tgt in card_targets)

        if cash_match and not card_match:
            payment_method = "cash"
        elif card_match and not cash_match:
            payment_method = "card"

    change_from: Optional[float] = None
    m = re.search(
        r"(?:решта|купюра|дам|буде|з\s+купюри|з)\s*(?:від|із|на)?\s*(\d+(?:[.,]\d+)?)",
        text_low,
    )
    if not m and payment_method == "cash":
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:грн|uah)", text_low)
    if m and payment_method == "cash":
        val = float(m.group(1).replace(",", "."))
        if val >= 20:
            change_from = val

    return payment_method, change_from


def _extract_phone(text: str) -> tuple[Optional[str], bool]:
    m_kw = re.search(
        r"(?:тел\.?|телефон|номер|моб\.?|вайбер|viber|telegram)\s*[:\-–—]?\s*(\+?\d[\d\s\-()]{4,16}\d)",
        text,
        flags=re.IGNORECASE,
    )
    if m_kw:
        digits = re.sub(r"\D", "", m_kw.group(1))
        if len(digits) in (10, 12) and (len(digits) == 10 or digits.startswith("380")):
            return digits[-10:], False
        return None, True

    m_any = re.search(r"(?<!\d)(\+?380\d{9}|0\d{9})(?!\d)", text)
    if m_any:
        digits = re.sub(r"\D", "", m_any.group(1))
        return digits[-10:], False

    m_short = re.search(r"(?<!\d)(\d{6,9})(?!\d)", text)
    if m_short:
        return None, True

    return None, False


def _extract_customer_name(text: str) -> Optional[str]:
    # Спочатку шукаємо явні конструкції типу "Звуть Артем", "Ім'я: Артем", "Клієнт Артем Крещенко"
    m_kw = re.search(
        r"(?:клієнт(?:ка)?|ім'?я|замовник|мене\s+звати|звати|звуть)\s*[:\-–—]?\s*([А-ЯІЇЄҐA-Z][а-яіїєґa-z']+)(?:\s+([А-ЯІЇЄҐA-Z][а-яіїєґa-z']+))?",
        text,
        flags=re.IGNORECASE,
    )
    if m_kw:
        w1 = (m_kw.group(1) or "").strip()
        w2 = (m_kw.group(2) or "").strip()
        forbidden = {
            "артем", "оплата", "карткою", "готівкою", "тел", "телефон", "номер",
        }
        if w1.lower() not in _GREETINGS_OR_FILLERS:
            if w2 and w2.lower() not in forbidden and not re.match(r"^\+?380|^\d", w2):
                return f"{w1.capitalize()} {w2.capitalize()}"
            return w1.capitalize()

    return None


def _clean_addr(raw: str) -> str:
    cut = re.split(_STOP_AFTER_ADDRESS, raw.strip(), maxsplit=1, flags=re.IGNORECASE)[0]
    cut = re.sub(r"\s+", " ", cut).strip(" ,.-")
    return cut


def _extract_address(text: str) -> tuple[Optional[str], bool]:
    low_all = text.lower()
    has_fake_place = any(re.search(r"\b" + re.escape(fp) + r"\b", low_all) for fp in _FAKE_PLACES)

    # 1. Явні префікси ("на адресу ...", "вулиця ...", "квартал ...", "проспект ...")
    m_prefix = re.search(
        r"(?:на\s+адресу|адреса|вулиця|вул\.?|проспект|просп\.?|провулок|пров\.?|бульвар|бул\.?|площа|пл\.?|квартал|кварт\.?|кв-л|м-н|мікрорайон)\s*[:\-–—]?\s*(.+)",
        text,
        flags=re.IGNORECASE,
    )
    if m_prefix:
        prefix_m = re.match(
            r"(?:на\s+адресу|адреса|вулиця|вул\.?|проспект|просп\.?|провулок|пров\.?|бульвар|бул\.?|площа|пл\.?|квартал|кварт\.?|кв-л|м-н|мікрорайон)",
            m_prefix.group(0),
            flags=re.IGNORECASE,
        )
        prefix_str = (prefix_m.group(0) if prefix_m else "").strip()
        tail = _clean_addr(m_prefix.group(1))
        if any(fp in tail.lower() for fp in _FAKE_PLACES):
            return None, True
        if tail:
            if prefix_str.lower() in ("на адресу", "адреса"):
                return tail, False
            return f"{prefix_str} {tail}".strip(), False

    # 2. Конструкція "на <Назва> <номер будинку>" (наприклад: "на Небесної Сотні 4" або "на Соборну 12")
    m_na = re.search(
        r"(?:^|[\s,;])на\s+([А-ЯІЇЄҐA-Z][а-яіїєґa-z'’\-]+(?:\s+[А-ЯІЇЄҐA-Zа-яіїєґa-z'’\-]+){0,3}\s+\d+[A-Za-zА-ЯІЇЄҐа-яіїєґ\-]*)",
        text,
    )
    if m_na:
        cand = _clean_addr(m_na.group(1))
        if any(fp in cand.lower() for fp in _FAKE_PLACES):
            return None, True
        first_w = cand.split()[0].lower() if cand.split() else ""
        if first_w not in {"оплату", "оплати", "картку", "карту", "готівку", "адресу", "планету", "місяць"}:
            if len(cand) >= 3 and not re.search(r"\b(шт|грн|uah|мл|л|кг|г)\b", cand, flags=re.IGNORECASE):
                return cand, False

    return None, has_fake_place


def _strip_address_from_item(part: str, text: str) -> str:
    res = part
    # Відсікаємо усе після "на <адресу/вулицю/квартал/будинок>" усередині фрагмента
    res = re.split(
        r"\s+\b(?:на\s+(?:адресу|вулицю|вул\.?|проспект|просп\.?|квартал|кварт\.?|будинок|буд\.?|[А-ЯІЇЄҐA-Z])|вулиця|вул\.?|проспект|просп\.?|квартал|кварт\.?|будинок|буд\.?)\b",
        res,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]

    # Якщо у вихідному тексті після назви позиції йде "на <...>", відрізаємо до кінця фрагмента
    m_cut = re.search(
        r"\s+\b(?:на\s+(?:адресу|вулицю|вул\.?|проспект|просп\.?|квартал|кварт\.?|[А-ЯІЇЄҐA-Z])|вулиця|вул\.?|квартал|кварт\.?)\b.*",
        res,
        flags=re.IGNORECASE,
    )
    if m_cut:
        res = res[:m_cut.start()]

    return res.strip(" ,.-")


def _extract_items(text: str) -> tuple[list[OrderItem], bool, list[str]]:
    items: list[OrderItem] = []
    vague_order = False
    unavailable_items: list[str] = []

    # Відсікаємо оплату, телефон, ім'я/звуть/клієнта
    cleaned = re.split(
        r"\b(?:оплата|оплати|оплатою|картк|готівк|тел\.?|телефон|номер|клієнт|ім'?я|замовник|звуть|решта|купюра)\b",
        text,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    cleaned = re.sub(r"^\s*замовлення\s*:\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\+?\d[\d\s\-()]{4,16}\d", " ", cleaned)

    raw_parts = re.split(r"[,;!\n]+|(?<!\d)\.(?!\d)|\s+(?:і|та|\+)\s+", cleaned)
    for raw_part in raw_parts:
        p = _strip_address_from_item(raw_part.strip(" -–—"), text)
        if not p:
            continue

        p_low = p.lower()
        words = re.findall(r"[а-яіїєґa-z']+", p_low)
        if not words or all(w in _GREETINGS_OR_FILLERS for w in words):
            continue
        if re.fullmatch(
            r"(?:кв\.?|квартира|буд\.?|будинок|корп\.?|корпус|оф\.?|офіс|під'?їзд|поверх)\s*\d+[A-Za-zА-ЯІЇЄҐа-яіїєґ\-]*",
            p,
            flags=re.IGNORECASE,
        ):
            continue
        if re.fullmatch(r"\d+(?:[.,]\d+)?", p):
            continue

        if any(w in p_low for w in ("найдешевш", "найдорожч", "на свій смак", "щось смачн", "будь-яку", "будь-які")):
            vague_order = True
            continue

        # Ховаємо десяткові об'єми (0.5, 1.5), щоб "0.5" не ставало кількістю 5
        p_no_vol = re.sub(r"\b\d+[.,]\d+\s*(?:л|мл|кг|г)?\b", "", p, flags=re.IGNORECASE)
        cnt_m = re.search(r"(?:^|\s)(\d+)\s*(?:шт\.?|х|x|\*)?(?:\s|$)", p_no_vol, flags=re.IGNORECASE)
        if not cnt_m:
            cnt_m = re.search(r"[xх*]\s*(\d+)\b", p_no_vol, flags=re.IGNORECASE)
        count = max(1, int(cnt_m.group(1))) if cnt_m else 1

        name = re.sub(r"\b\d+\s*шт\.?\b", "", p, flags=re.IGNORECASE)
        name = re.sub(r"[xх*]\s*\d+\b", "", name, flags=re.IGNORECASE)
        name = re.sub(
            r"^\s*(?:замовлення|хочу|візьму|привезіть|доставте|замовте|будь\s+ласка|мені)\s*[:\-]?\s*",
            "",
            name,
            flags=re.IGNORECASE,
        )
        if cnt_m and not re.search(r"[A-Za-zА-ЯІЇЄҐа-яіїєґ]", name):
            continue
        name = re.sub(r"^\d+\s+", "", name).strip(" ,.-")
        name_low = name.lower()

        name_words = re.findall(r"[а-яіїєґa-z']+", name_low)
        if len(name) < 2 or not name_words or all(w in _GREETINGS_OR_FILLERS for w in name_words):
            continue

        price = None
        for kw, pr in _MENU_PRICES.items():
            if kw in name_low:
                price = pr
                break

        if price is not None:
            items.append(OrderItem(raw_name=name, count=count, price_per_item=price))
        else:
            if cnt_m or len(name_words) >= 1:
                unavailable_items.append(name)

    return items, vague_order, unavailable_items


class MockLLMProvider(BaseLLMProvider):
    def __init__(
        self,
        delay_ms: Optional[int] = None,
        failure_kind: Optional[str] = None,
        failure_rate: Optional[float] = None,
        model_name: Optional[str] = None,
        provider_name: str = "mock",
    ):
        self.delay_ms = delay_ms
        self.failure_kind = failure_kind
        self.failure_rate = failure_rate
        self.model_name = model_name or settings.llm_model
        self.provider_name = provider_name

    async def extract_order_data(
        self,
        prompt_text: str,
        timeout_s: float = 6.0,
        connect_timeout_s: float = 2.0,
        stream_idle_timeout_s: float = 3.0,
    ) -> tuple[StructuredOrderOutput, ProviderCallMeta]:
        t0 = time.monotonic()
        delay = self.delay_ms if self.delay_ms is not None else settings.mock_delay_ms
        f_kind = self.failure_kind if self.failure_kind is not None else settings.mock_failure_kind
        f_rate = self.failure_rate if self.failure_rate is not None else settings.mock_failure_rate

        if delay > 0:
            sleep_s = delay / 1000.0
            if sleep_s > timeout_s:
                await asyncio.sleep(timeout_s)
                raise ProviderException("timeout", "Провайдер не відповів за відведений час", retryable=True)
            await asyncio.sleep(sleep_s)

        if f_kind == "none" and f_rate > 0 and random.random() < f_rate:
            f_kind = random.choice(["timeout", "rate_limit", "unavailable"])

        if f_kind == "timeout":
            raise ProviderException("timeout", "Провайдер не відповів за відведений час", retryable=True)
        if f_kind == "rate_limit":
            raise ProviderException("rate_limit", "Перевищено ліміт запитів провайдера (429)", retryable=True, retry_after_s=10)
        if f_kind == "unavailable":
            raise ProviderException("provider_unavailable", "АІ-сервіс тимчасово недоступний (503)", retryable=True, retry_after_s=15)
        if f_kind == "auth":
            raise ProviderException("auth", "Помилка автентифікації API-ключа (401)", retryable=False)
        if f_kind == "invalid_json":
            raise ProviderException("invalid_output", "Модель повернула невалідну JSON-структуру", retryable=True)
        if f_kind == "mid_stream":
            await asyncio.sleep(min(0.05, stream_idle_timeout_s))
            raise ProviderException("provider_unavailable", "Обрив потоку відповіді моделі посеред генерації", retryable=True)

        text_low = prompt_text.lower()
        if "невалідний" in text_low or "години" in text_low:
            out = StructuredOrderOutput(address="", is_valid_order=False)
        else:
            address, bad_address = _extract_address(prompt_text)
            customer_name = _extract_customer_name(prompt_text)
            phone, bad_phone = _extract_phone(prompt_text)
            payment_method, change_from = _extract_payment(text_low)
            items, vague_order, unavailable_items = _extract_items(prompt_text)

            missing_fields = []
            if not customer_name:
                missing_fields.append("customer_name")
            if not phone or bad_phone:
                missing_fields.append("phone")
            if not address or bad_address:
                missing_fields.append("address")
            if payment_method == "unknown":
                missing_fields.append("payment_method")
            if not items:
                missing_fields.append("items")
            if vague_order:
                missing_fields.append("vague_order")
            if unavailable_items:
                missing_fields.append("unavailable_items")

            out = StructuredOrderOutput(
                address=address,
                customer_name=customer_name,
                phone=phone,
                items=items,
                payment_method=payment_method,
                cash_change_from=change_from,
                missing_fields=missing_fields,
                is_valid_order=True,
            )

        tokens_in = max(12, len(prompt_text) // 4)
        tokens_out = 68
        cost = round((tokens_in * 0.0000001) + (tokens_out * 0.0000004), 6)
        ttft = round((time.monotonic() - t0) * 1000, 2)
        meta = ProviderCallMeta(
            provider=self.provider_name,
            model=self.model_name,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost,
            cost_estimated=True,
            ttft_ms=ttft,
        )
        return out, meta