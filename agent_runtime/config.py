from __future__ import annotations

import ipaddress
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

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


_TRUE = {"1", "true", "yes", "on"}
_LOCAL_SUFFIXES = (".local", ".lan", ".internal", ".intranet", ".home.arpa", ".localhost")


def _network_section(workspace_root: str | Path = ".") -> dict[str, Any]:
    section = load_agent_config(workspace_root).get("network", {})
    return section if isinstance(section, dict) else {}


def local_only(workspace_root: str | Path = ".") -> bool:
    """Whether model services must be on this machine or the operator's own network.

    Set with ``network.local_only: true`` or ``AIMAX_LOCAL_ONLY=1``. When on, a
    service address that points anywhere else is an error instead of a request.
    """
    env = os.environ.get("AIMAX_LOCAL_ONLY", "").strip().lower()
    if env:
        return env in _TRUE
    return _network_section(workspace_root).get("local_only") is True


def local_hosts(workspace_root: str | Path = ".") -> list[str]:
    """Extra host names that count as local: ``network.allowed_hosts`` plus ``AIMAX_LOCAL_HOSTS`` (comma separated)."""
    configured = _network_section(workspace_root).get("allowed_hosts")
    hosts = [item for item in configured if isinstance(item, str)] if isinstance(configured, list) else []
    hosts += os.environ.get("AIMAX_LOCAL_HOSTS", "").split(",")
    return [host.strip().lower() for host in hosts if host.strip()]


def is_local_address(url: str, allowed_hosts: list[str] | None = None) -> bool:
    """Whether *url* names this machine or a private network, judged from the address alone (no DNS lookup).

    Loopback, private and link-local IP addresses are local; so are localhost,
    names without a dot, names under an intranet suffix such as ``.local``,
    and any host listed in *allowed_hosts*.
    """
    text = (url or "").strip()
    host = (urlsplit(text if "//" in text else f"//{text}").hostname or "").lower().rstrip(".")
    if not host:
        return False
    if host in (allowed_hosts or []):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host == "localhost" or "." not in host or host.endswith(_LOCAL_SUFFIXES)
    return address.is_loopback or address.is_private or address.is_link_local


def _local_checked(url: str, setting: str, workspace_root: str | Path = ".") -> str:
    """Return *url*, refusing one that leaves the local network when local-only is on."""
    if url and local_only(workspace_root) and not is_local_address(url, local_hosts(workspace_root)):
        raise RuntimeError(
            f"network.local_only is on, but {setting} is {url}, which is not on this machine or a private network. "
            f"Set {setting} to your own service (it falls back to a hosted default when left empty), "
            "or list the host under network.allowed_hosts if it is yours."
        )
    return url


def llm_model(workspace_root: str | Path = ".") -> str:
    return config_value("llm", "model", ["AIMAX_LLM_MODEL"], DEFAULT_LLM_MODEL, workspace_root)


def llm_model_provider(workspace_root: str | Path = ".") -> str:
    return config_value("llm", "model_provider", ["AIMAX_LLM_MODEL_PROVIDER"], DEFAULT_LLM_MODEL_PROVIDER, workspace_root)


def llm_base_url(workspace_root: str | Path = ".") -> str:
    return _local_checked(config_value("llm", "base_url", ["AIMAX_LLM_BASE_URL"], DEFAULT_LLM_BASE_URL, workspace_root), "llm.base_url", workspace_root)


def llm_api_key(workspace_root: str | Path = ".") -> str:
    return config_value("llm", "api_key", ["AIMAX_LLM_API_KEY", "AIMAX_API_KEY"], "", workspace_root)


def llm_cli_command(workspace_root: str | Path = ".") -> Any:
    """The local agent CLI to use as the text model (a ``CliCommand``), or [] to use the llm API settings.

    When one is set it serves everything that needs a text model: the conversation,
    planning, and the image-reading steps of a render.

    AIMAX_LLM_CLI (a preset name such as "claude") wins, then an explicit
    ``llm.command`` list, then the ``llm.cli`` preset name.
    """
    from .cli_chat_model import as_command, preset_command

    section = load_agent_config(workspace_root).get("llm", {})
    section = section if isinstance(section, dict) else {}
    if local_only(workspace_root) and (os.environ.get("AIMAX_LLM_CLI", "").strip() or section.get("command") or section.get("cli")):
        # What an agent CLI talks to cannot be checked from here, and the known ones use hosted models.
        raise RuntimeError("network.local_only is on, so an agent CLI cannot be the text model (llm.cli, llm.command, AIMAX_LLM_CLI). Use llm.base_url with a model served on this machine or your own network.")
    model = config_value("llm", "cli_model", ["AIMAX_LLM_CLI_MODEL"], "", workspace_root)
    if preset := os.environ.get("AIMAX_LLM_CLI", "").strip():
        return preset_command(preset, model)
    command = section.get("command")
    if isinstance(command, list) and command and all(isinstance(item, str) for item in command):
        return as_command(command)
    if isinstance(section.get("cli"), str) and section["cli"].strip():
        return preset_command(section["cli"], model)
    return []


def image_model(workspace_root: str | Path = ".") -> str:
    return config_value("image", "model", ["AIMAX_IMAGE_MODEL"], DEFAULT_IMAGE_MODEL, workspace_root)


def image_base_url(workspace_root: str | Path = ".") -> str:
    return _local_checked(config_value("image", "base_url", ["AIMAX_IMAGE_BASE_URL"], DEFAULT_IMAGE_BASE_URL, workspace_root), "image.base_url", workspace_root)


def image_api_key(workspace_root: str | Path = ".") -> str:
    return config_value("image", "api_key", ["AIMAX_IMAGE_API_KEY", "AIMAX_LLM_API_KEY", "AIMAX_API_KEY"], llm_api_key(workspace_root), workspace_root)


def image_num_candidates(workspace_root: str | Path = ".") -> int:
    return image_candidate_count_from_config(load_agent_config(workspace_root))



def embedding_model(workspace_root: str | Path = ".") -> str:
    return config_value("embedding", "model", ["AIMAX_EMBEDDING_MODEL"], DEFAULT_EMBEDDING_MODEL, workspace_root)


def embedding_model_provider(workspace_root: str | Path = ".") -> str:
    return config_value("embedding", "model_provider", ["AIMAX_EMBEDDING_MODEL_PROVIDER"], DEFAULT_EMBEDDING_MODEL_PROVIDER, workspace_root)


def embedding_base_url(workspace_root: str | Path = ".") -> str:
    return _local_checked(config_value("embedding", "base_url", ["AIMAX_EMBEDDING_BASE_URL"], "", workspace_root), "embedding.base_url", workspace_root)


def embedding_api_key(workspace_root: str | Path = ".") -> str:
    return config_value("embedding", "api_key", ["AIMAX_EMBEDDING_API_KEY"], "", workspace_root)


def reranker_model(workspace_root: str | Path = ".") -> str:
    return config_value("reranker", "model", ["AIMAX_RERANKER_MODEL"], DEFAULT_RERANKER_MODEL, workspace_root)


def reranker_base_url(workspace_root: str | Path = ".") -> str:
    return _local_checked(config_value("reranker", "base_url", ["AIMAX_RERANKER_BASE_URL"], "", workspace_root), "reranker.base_url", workspace_root)


def reranker_api_key(workspace_root: str | Path = ".") -> str:
    return config_value("reranker", "api_key", ["AIMAX_RERANKER_API_KEY"], "", workspace_root)


def video_model(workspace_root: str | Path = ".") -> str:
    return config_value("video", "model", ["AIMAX_VIDEO_MODEL"], DEFAULT_VIDEO_MODEL, workspace_root)


def video_base_url(workspace_root: str | Path = ".") -> str:
    return _local_checked(config_value("video", "base_url", ["AIMAX_VIDEO_BASE_URL"], DEFAULT_VIDEO_BASE_URL, workspace_root), "video.base_url", workspace_root)


def video_api_key(workspace_root: str | Path = ".") -> str:
    return config_value("video", "api_key", ["AIMAX_VIDEO_API_KEY", "AIMAX_LLM_API_KEY", "AIMAX_API_KEY"], llm_api_key(workspace_root), workspace_root)


def api_provider_from_base_url(base_url: str) -> str:
    normalized = base_url.strip().lower()
    if "openrouter.ai" in normalized:
        return "openrouter"
    if "yunwu.ai" in normalized:
        return "yunwu"
    return ""


def image_provider(workspace_root: str | Path = ".") -> str:
    """Explicit image.provider (needed for local backends such as comfyui), else inferred from image.base_url."""
    explicit = config_value("image", "provider", ["AIMAX_IMAGE_PROVIDER"], "", workspace_root).strip().lower()
    return explicit or api_provider_from_base_url(image_base_url(workspace_root))


def video_provider(workspace_root: str | Path = ".") -> str:
    """Explicit video.provider, else inferred from video.base_url.

    OpenRouter/Yunwu are API gateways recognised by their domain, so users
    only configure base_url for them. A local backend such as comfyui has no
    recognisable domain and must be named with ``provider``.
    """
    explicit = config_value("video", "provider", ["AIMAX_VIDEO_PROVIDER"], "", workspace_root).strip().lower()
    return explicit or api_provider_from_base_url(video_base_url(workspace_root))


def comfyui_options(section: str, workspace_root: str | Path = ".") -> dict[str, Any]:
    """Constructor arguments for the ComfyUI generator configured in *section* ("image" or "video")."""
    payload = load_agent_config(workspace_root).get(section, {})
    payload = payload if isinstance(payload, dict) else {}
    prefix = f"AIMAX_{section.upper()}"
    root = Path(workspace_root).resolve()

    def workflow_path(key: str) -> str:
        value = config_value(section, key, [f"{prefix}_{key.upper()}"], "", workspace_root)
        if not value:
            return ""
        path = Path(value).expanduser()
        return str(path if path.is_absolute() else root / path)

    options: dict[str, Any] = {
        "workflow": workflow_path("workflow"),
        "base_url": _local_checked(config_value(section, "base_url", [f"{prefix}_BASE_URL"], "", workspace_root), f"{section}.base_url", workspace_root),
        "api_key": config_value(section, "api_key", [f"{prefix}_API_KEY"], "", workspace_root),
    }
    if section == "image":
        options["reference_workflow"] = workflow_path("reference_workflow")
    for key in ("width", "height", "timeout_seconds"):
        if isinstance(payload.get(key), (int, float)) and not isinstance(payload.get(key), bool):
            options[key] = payload[key]
    if isinstance(payload.get("negative_prompt"), str):
        options["negative_prompt"] = payload["negative_prompt"]
    params = dict(payload["params"]) if isinstance(payload.get("params"), dict) else {}
    try:
        override = json.loads(os.environ.get(f"{prefix}_PARAMS") or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{prefix}_PARAMS must be a JSON object: {exc}") from exc
    if isinstance(override, dict):
        params.update(override)
    if params:
        options["params"] = params
    return options
