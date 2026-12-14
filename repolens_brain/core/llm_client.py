"""LLM client — abstraction over OpenAI-compatible APIs (DeepSeek, OpenAI, etc.).

Provides a simple interface for extracting engineering decisions from
commit diffs, configurable via environment variables:

  - DEEPSEEK_API_KEY  → deepseek-chat (default)
  - OPENAI_API_KEY    → gpt-4o
  - LLM_MODEL         → override model name
  - LLM_BASE_URL      → override API base URL
"""

import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)


def _get_client():
    """Create an OpenAI-compatible client from environment config."""
    try:
        from openai import OpenAI
    except ImportError:
        logger.error("openai not installed. pip install openai")
        return None

    api_key = os.getenv("DEEPSEEK_API_KEY") or os.getenv("OPENAI_API_KEY") or ""
    if not api_key:
        return None

    base_url = os.getenv("LLM_BASE_URL", "")
    if not base_url:
        if os.getenv("DEEPSEEK_API_KEY"):
            base_url = "https://api.deepseek.com"

    kwargs = {"api_key": api_key}
    if base_url:
        kwargs["base_url"] = base_url
    return OpenAI(**kwargs)


def _model_name() -> str:
    default = "deepseek-chat" if os.getenv("DEEPSEEK_API_KEY") else "gpt-4o"
    return os.getenv("LLM_MODEL", default)


def _temperature() -> float:
    try:
        return float(os.getenv("LLM_TEMPERATURE", "0.1"))
    except ValueError:
        return 0.1


def available() -> bool:
    """Check whether an LLM is configured and reachable."""
    return _get_client() is not None


def chat(
    system_prompt: str,
    user_prompt: str,
    max_tokens: int = 1024,
) -> Optional[str]:
    """Send a prompt to the configured LLM and return the response text.

    Returns None if no API key is configured or the call fails.
    """
    client = _get_client()
    if client is None:
        logger.warning("No LLM API key configured. Set DEEPSEEK_API_KEY or OPENAI_API_KEY.")
        return None

    model = _model_name()
    temp = _temperature()

    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            max_tokens=max_tokens,
            temperature=temp,
        )
        return response.choices[0].message.content or ""
    except Exception as e:
        logger.error("LLM call failed: %s", e)
        return None
