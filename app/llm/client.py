"""Claude 호출 공통부: 구조화 출력, 응답 캐시, 실패 시 None 반환.

- 같은 입력이면 캐시 파일에서 바로 돌려준다 (데모 안정성 §8 체크리스트)
- LLM_MODE=cache_only면 캐시에 없을 때 호출하지 않고 None
- 호출이 실패하거나 거절되면 None → 각 기능이 규칙 기반 결과로 대신한다
"""

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

from app.config import get_settings

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

FALLBACK_BETA = "server-side-fallback-2026-07-01"

_client: anthropic.Anthropic | None = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(timeout=get_settings().llm_timeout_seconds)
    return _client


_PHONE = re.compile(r"\b01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}\b|\b0\d{1,2}[-\s.]\d{3,4}[-\s.]\d{4}\b")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_STUDENT_ID = re.compile(r"\b20\d{6,8}\b")


def mask_pii(text: str) -> str:
    """LLM에 보내기 전 연락처·학번을 가린다 (SPEC §10 개인정보 답변)."""
    text = _EMAIL.sub("[이메일]", text)
    text = _PHONE.sub("[전화번호]", text)
    return _STUDENT_ID.sub("[번호]", text)


def _cache_path(kind: str, key_payload: dict) -> Path:
    raw = json.dumps(key_payload, ensure_ascii=False, sort_keys=True, default=str)
    digest = hashlib.sha256(raw.encode()).hexdigest()[:24]
    return Path(get_settings().llm_cache_dir) / kind / f"{digest}.json"


def call_structured(
    kind: str,
    system: str,
    user: str,
    output_model: type[T],
    effort: str = "low",
    max_tokens: int = 16000,
) -> T | None:
    settings = get_settings()
    if settings.llm_mode == "off":
        return None

    path = _cache_path(kind, {"model": settings.llm_model, "system": system, "user": user})
    if path.exists():
        try:
            return output_model.model_validate_json(path.read_text(encoding="utf-8"))
        except ValidationError:
            path.unlink(missing_ok=True)  # 스키마가 바뀐 옛 캐시

    if settings.llm_mode == "cache_only":
        return None

    try:
        response = _get_client().beta.messages.parse(
            model=settings.llm_model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=output_model,
            output_config={"effort": effort},
            betas=[FALLBACK_BETA],
            fallbacks="default",
        )
    except anthropic.AuthenticationError:
        log.warning("LLM 인증 실패: ANTHROPIC_API_KEY를 확인하세요. 규칙 기반으로 대신합니다")
        return None
    except anthropic.RateLimitError:
        log.warning("LLM 요청 한도 초과. 규칙 기반으로 대신합니다")
        return None
    except anthropic.APIStatusError as e:
        log.warning("LLM API 오류 %s: %s", e.status_code, e.message)
        return None
    except anthropic.APIConnectionError:
        log.warning("LLM 네트워크 오류. 규칙 기반으로 대신합니다")
        return None

    if response.stop_reason == "refusal":
        log.warning("LLM이 요청을 거절했습니다 (%s)", kind)
        return None
    parsed = response.parsed_output
    if parsed is None:
        return None

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(parsed.model_dump_json(), encoding="utf-8")
    return parsed
