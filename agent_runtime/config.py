from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from utils.image_selection import image_candidate_count_from_config

DEFAULT_LLM_MODEL = "gpt-5.5"
DEFAULT_LLM_MODEL_PROVIDER = "openai"
DEFAULT_LLM_BASE_URL = "https://yunwu.ai/v1"
DEFAULT_IMAGE_MODEL = "gemini-3.1-flash-image-preview"
DEFAULT_IMAGE_BASE_URL = "https://yunwu.ai"
DEFAULT_VIDEO_MODEL = "veo3.1-fast"
DEFAULT_VIDEO_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_EMBEDDING_MODEL = "text-embedding-3-small"
DEFAULT_EMBEDDING_MODEL_PROVIDER = "openai"
DEFAULT_RERANKER_MODEL = "BAAI/bge-reranker-v2-m3"


@lru_cache(maxsize=4)
def load_agent_config(workspace_root: str | Path = ".") -> dict[str, Any]:
    path = Path(workspace_root).resolve() / "configs" / "agent.local.yaml"
    if not path.exists():
        return {}
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise RuntimeError(f"Invalid configs/agent.local.yaml: {exc}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("configs/agent.local.yaml must be a YAML mapping")
    return payload


def config_value(section: str, key: str, env_names: list[str], default: str = "", workspace_root: str | Path = ".") -> str:
    for env_name in env_names:
        value = os.environ.get(env_name)
        if value:
            return value
    section_payload = load_agent_config(workspace_root).get(section, {})
    if isinstance(section_payload, dict):
        value = section_payload.get(key)
        if isinstance(value, str) and value:
            return value
    return default


def llm_model(workspace_root: str | Path = ".") -> str:
    return config_value("llm", "model", ["AVMAX_LLM_MODEL"], DEFAULT_LLM_MODEL, workspace_root)


def llm_model_provider(workspace_root: str | Path = ".") -> str:
    return config_value("llm", "model_provider", ["AVMAX_LLM_MODEL_PROVIDER"], DEFAULT_LLM_MODEL_PROVIDER, workspace_root)


def llm_base_url(workspace_root: str | Path = ".") -> str:
    return config_value("llm", "base_url", ["AVMAX_LLM_BASE_URL"], DEFAULT_LLM_BASE_URL, workspace_root)


def llm_api_key(workspace_root: str | Path = ".") -> str:
    return config_value("llm", "api_key", ["AVMAX_LLM_API_KEY", "AVMAX_API_KEY"], "", workspace_root)


def image_model(workspace_root: str | Path = ".") -> str:
    return config_value("image", "model", ["AVMAX_IMAGE_MODEL"], DEFAULT_IMAGE_MODEL, workspace_root)


def image_base_url(workspace_root: str | Path = ".") -> str:
    return config_value("image", "base_url", ["AVMAX_IMAGE_BASE_URL"], DEFAULT_IMAGE_BASE_URL, workspace_root)


def image_api_key(workspace_root: str | Path = ".") -> str:
    return config_value("image", "api_key", ["AVMAX_IMAGE_API_KEY", "AVMAX_LLM_API_KEY", "AVMAX_API_KEY"], llm_api_key(workspace_root), workspace_root)


def image_num_candidates(workspace_root: str | Path = ".") -> int:
    return image_candidate_count_from_config(load_agent_config(workspace_root))



def embedding_model(workspace_root: str | Path = ".") -> str:
    return config_value("embedding", "model", ["AVMAX_EMBEDDING_MODEL"], DEFAULT_EMBEDDING_MODEL, workspace_root)


def embedding_model_provider(workspace_root: str | Path = ".") -> str:
    return config_value("embedding", "model_provider", ["AVMAX_EMBEDDING_MODEL_PROVIDER"], DEFAULT_EMBEDDING_MODEL_PROVIDER, workspace_root)


def embedding_base_url(workspace_root: str | Path = ".") -> str:
    return config_value("embedding", "base_url", ["AVMAX_EMBEDDING_BASE_URL"], "", workspace_root)


def embedding_api_key(workspace_root: str | Path = ".") -> str:
    return config_value("embedding", "api_key", ["AVMAX_EMBEDDING_API_KEY"], "", workspace_root)


def reranker_model(workspace_root: str | Path = ".") -> str:
    return config_value("reranker", "model", ["AVMAX_RERANKER_MODEL"], DEFAULT_RERANKER_MODEL, workspace_root)


def reranker_base_url(workspace_root: str | Path = ".") -> str:
    return config_value("reranker", "base_url", ["AVMAX_RERANKER_BASE_URL"], "", workspace_root)


def reranker_api_key(workspace_root: str | Path = ".") -> str:
    return config_value("reranker", "api_key", ["AVMAX_RERANKER_API_KEY"], "", workspace_root)


def video_model(workspace_root: str | Path = ".") -> str:
    return config_value("video", "model", ["AVMAX_VIDEO_MODEL"], DEFAULT_VIDEO_MODEL, workspace_root)


def video_base_url(workspace_root: str | Path = ".") -> str:
    return config_value("video", "base_url", ["AVMAX_VIDEO_BASE_URL"], DEFAULT_VIDEO_BASE_URL, workspace_root)


def video_api_key(workspace_root: str | Path = ".") -> str:
    return config_value("video", "api_key", ["AVMAX_VIDEO_API_KEY", "AVMAX_LLM_API_KEY", "AVMAX_API_KEY"], llm_api_key(workspace_root), workspace_root)


def api_provider_from_base_url(base_url: str) -> str:
    normalized = base_url.strip().lower()
    if "openrouter.ai" in normalized:
        return "openrouter"
    if "yunwu.ai" in normalized:
        return "yunwu"
    return ""


def image_provider(workspace_root: str | Path = ".") -> str:
    """Explicit image.provider (needed for local backends such as comfyui), else inferred from image.base_url."""
    explicit = config_value("image", "provider", ["AVMAX_IMAGE_PROVIDER"], "", workspace_root).strip().lower()
    return explicit or api_provider_from_base_url(image_base_url(workspace_root))


def video_provider(workspace_root: str | Path = ".") -> str:
    """Explicit video.provider, else inferred from video.base_url.

    OpenRouter/Yunwu are API gateways recognised by their domain, so users
    only configure base_url for them. A local backend such as comfyui has no
    recognisable domain and must be named with ``provider``.
    """
    explicit = config_value("video", "provider", ["AVMAX_VIDEO_PROVIDER"], "", workspace_root).strip().lower()
    return explicit or api_provider_from_base_url(video_base_url(workspace_root))


def comfyui_options(section: str, workspace_root: str | Path = ".") -> dict[str, Any]:
    """Constructor arguments for the ComfyUI generator configured in *section* ("image" or "video")."""
    payload = load_agent_config(workspace_root).get(section, {})
    payload = payload if isinstance(payload, dict) else {}
    prefix = f"AVMAX_{section.upper()}"
    root = Path(workspace_root).resolve()

    def workflow_path(key: str) -> str:
        value = config_value(section, key, [f"{prefix}_{key.upper()}"], "", workspace_root)
        if not value:
            return ""
        path = Path(value).expanduser()
        return str(path if path.is_absolute() else root / path)

    options: dict[str, Any] = {
        "workflow": workflow_path("workflow"),
        "base_url": config_value(section, "base_url", [f"{prefix}_BASE_URL"], "", workspace_root),
        "api_key": config_value(section, "api_key", [f"{prefix}_API_KEY"], "", workspace_root),
    }
    if section == "image":
        options["reference_workflow"] = workflow_path("reference_workflow")
    for key in ("width", "height", "timeout_seconds"):
        if isinstance(payload.get(key), (int, float)) and not isinstance(payload.get(key), bool):
            options[key] = payload[key]
    if isinstance(payload.get("negative_prompt"), str):
        options["negative_prompt"] = payload["negative_prompt"]
    if isinstance(payload.get("params"), dict):
        options["params"] = payload["params"]
    return options
