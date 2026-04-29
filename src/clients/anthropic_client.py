from __future__ import annotations

import json
from typing import Any

import anthropic
from loguru import logger
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from src.processors.image_preprocessor import preprocess_for_vision
from src.utils.image_utils import detect_media_type, resize_if_large, to_base64


def build_client(api_key: str) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=api_key)


def _parse_json_response(text: str) -> Any:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    return json.loads(text)


def extract_reviews_from_image(
    client: anthropic.Anthropic,
    image_bytes: bytes,
    system_prompt: str,
    primary_model: str,
    fallback_model: str,
) -> list[dict]:
    try:
        image_bytes = preprocess_for_vision(image_bytes)
        media_type = "image/jpeg"
    except Exception as exc:
        logger.warning(f"Image preprocessing failed ({exc}), using original")
        image_bytes = resize_if_large(image_bytes)
        media_type = detect_media_type(image_bytes)
    b64 = to_base64(image_bytes)

    for model in (primary_model, fallback_model):
        try:
            result = _call_vision(client, model, b64, media_type, system_prompt)
            logger.debug(f"Vision extraction successful with model={model}")
            return result
        except anthropic.AuthenticationError:
            logger.error("Anthropic API key is invalid — check ANTHROPIC_API_KEY in .env")
            raise  # fatal: halt the run, no point continuing without a valid key
        except anthropic.BadRequestError as exc:
            err_str = str(exc).lower()
            if "credit" in err_str or "billing" in err_str or "insufficient" in err_str:
                logger.error(
                    "Anthropic account has insufficient credits — "
                    "top up at console.anthropic.com and retry"
                )
                raise  # fatal: every subsequent call will fail the same way
            logger.error(f"Vision extraction bad request on {model}: {exc}")
            if model == fallback_model:
                return []
        except anthropic.RateLimitError:
            logger.warning(f"Rate limit on {model}, trying fallback")
        except Exception as exc:
            logger.error(f"Vision extraction failed with {model}: {exc}")
            if model == fallback_model:
                return []
    return []


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    retry=retry_if_exception_type(anthropic.RateLimitError),
)
def _call_vision(
    client: anthropic.Anthropic,
    model: str,
    b64: str,
    media_type: str,
    system_prompt: str,
) -> list[dict]:
    response = client.messages.create(
        model=model,
        max_tokens=2048,
        system=system_prompt,
        messages=[{
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": b64,
                    },
                },
                {
                    "type": "text",
                    "text": "Extract all reviews from this image. Return only the JSON array.",
                },
            ],
        }],
    )
    return _parse_json_response(response.content[0].text)


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    retry=retry_if_exception_type((anthropic.RateLimitError, anthropic.APIStatusError)),
)
def extract_from_text(
    client: anthropic.Anthropic,
    message_body: str,
    system_prompt: str,
    model: str,
) -> dict:
    prompt = system_prompt.replace("{message_body}", message_body)
    response = client.messages.create(
        model=model,
        max_tokens=512,
        messages=[{"role": "user", "content": prompt}],
    )
    return _parse_json_response(response.content[0].text)


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    retry=retry_if_exception_type((anthropic.RateLimitError, anthropic.APIStatusError)),
)
def rank_reviews_for_best(
    client: anthropic.Anthropic,
    reviews_json: str,
    system_prompt: str,
    model: str,
) -> list[dict]:
    prompt = system_prompt.replace("{reviews_json}", reviews_json)
    response = client.messages.create(
        model=model,
        max_tokens=1024,
        messages=[{"role": "user", "content": prompt}],
    )
    return _parse_json_response(response.content[0].text)
