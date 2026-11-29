import asyncio
import json
import urllib.request

from pydantic import BaseModel

class ModelConfig(BaseModel):
    host: str
    api_key: str = "none"
    model: str


def props_url(host: str) -> str:
    """llama.cpp's /props, next to its OpenAI-style /v1 endpoint."""
    return host.rstrip("/").removesuffix("/v1") + "/props"


def window_from_props(props) -> int | None:
    """The context window one request gets (per slot), as llama.cpp reports it."""
    try:
        n = props["default_generation_settings"]["n_ctx"]
    except (KeyError, TypeError):
        return None
    return n if isinstance(n, int) and n > 0 else None


async def fetch_context_window(host: str) -> int | None:
    """Ask the model server how big its window is. None when it can't say (not llama.cpp,
    still loading, unreachable): the UI then shows the tokens without a total."""
    def get():
        with urllib.request.urlopen(props_url(host), timeout=3) as response:
            return json.load(response)
    try:
        return window_from_props(await asyncio.to_thread(get))
    except (OSError, ValueError):
        return None
