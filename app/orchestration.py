import os
import json
import re
from pathlib import Path
from app.gateway import gateway
from app.models import ParsedOrderLLM
from app.telemetry import logger
from app.providers.mock import ProviderException

BASE_DIR = Path(__file__).resolve().parent.parent
PROMPT_FILE = BASE_DIR / "prompts" / "parse_order" / "v1.md"

def render_prompt(input_text: str) -> str:
    if not PROMPT_FILE.exists():
        PROMPT_FILE.parent.mkdir(parents=True, exist_ok=True)
        content = """---
model_role: system
temperature: 0.0
max_tokens: 800
schema_version: ParsedOrderLLM@1
---
Ви — AI-асистент диспетчера кур'єрської доставки.
ВХІДНІ ДАНІ:
<<<
{{ input_text }}
>>>"""
        with open(PROMPT_FILE, "w", encoding="utf-8") as f:
            f.write(content)

    with open(PROMPT_FILE, "r", encoding="utf-8") as f:
        template = f.read()
    
    body = re.sub(r"^---.*?---", "", template, flags=re.DOTALL).strip()
    return body.replace("{{ input_text }}", input_text)

def validate_content(llm_data: ParsedOrderLLM, raw_input: str):
    if llm_data.is_valid_order and not llm_data.address:
        raise ValueError("Domain rule failed: valid order must have address")
    
    if llm_data.phone and llm_data.phone not in raw_input:
        digits_phone = re.sub(r"\D", "", llm_data.phone)
        digits_raw = re.sub(r"\D", "", raw_input)
        if digits_phone not in digits_raw:
            raise ValueError("Content check failed: phone number not found in raw input")

async def orchestrate_parse_order(input_text: str, request_id: str = "req-default") -> ParsedOrderLLM:
    prompt = render_prompt(input_text)
    
    try:
        raw_res = await gateway.parse_order(prompt, request_id)
        parsed_json = json.loads(raw_res["raw_text"])
        model_obj = ParsedOrderLLM.model_validate(parsed_json)
        validate_content(model_obj, input_text)
        
        logger.info(
            "llm_call_success",
            extra={"request_id": request_id, "prompt_version": "v1", "model": raw_res.get("model", "mock")}
        )
        return model_obj
    except ProviderException:
        raise
    except Exception as e:
        logger.warning(f"First attempt validation failed ({e}), retrying once...", extra={"request_id": request_id})
        
        retry_prompt = prompt + f"\n\nУВАГА: Попередня відповідь мала помилку ({e}). Виправ її!"
        try:
            raw_res = await gateway.parse_order(retry_prompt, request_id)
            parsed_json = json.loads(raw_res["raw_text"])
            model_obj = ParsedOrderLLM.model_validate(parsed_json)
            validate_content(model_obj, input_text)
            return model_obj
        except ProviderException:
            raise
        except Exception as retry_err:
            logger.error(f"Retry validation failed: {retry_err}", extra={"request_id": request_id})
            raise RuntimeError("invalid_output")

class OrchestratorAdapter:
    async def process_text(self, text: str) -> ParsedOrderLLM:
        return await orchestrate_parse_order(text)

orchestrator = OrchestratorAdapter()