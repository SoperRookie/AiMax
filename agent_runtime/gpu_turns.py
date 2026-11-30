"""Turn-taking on one GPU between a local LLM server (Ollama) and ComfyUI.

Both keep their models in GPU memory between calls. A render alternates
between them (the LLM picks reference images, ComfyUI draws) and also runs
such steps concurrently, so left alone they push each other into system
memory and a three-minute video job takes half an hour.

``GpuTurns`` makes them take turns: only one side works at a time, and when
the turn changes hands the side that just finished is asked to unload. The
unloaded side reloads on its next call, which costs seconds rather than the
minutes lost to contention.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import aiohttp
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import ConfigDict

_LOCAL_HOSTS = ("//127.0.0.1", "//localhost", "//[::1]")


def is_local(url: str) -> bool:
    return any(host in (url or "") for host in _LOCAL_HOSTS)


async def _unload_ollama(llm_base_url: str) -> None:
    root = llm_base_url.strip().rstrip("/")
    root = root[:-3] if root.endswith("/v1") else root
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
        async with session.get(f"{root}/api/ps") as response:
            if response.status != 200:
                return  # a local server, but not Ollama
            loaded = (await response.json(content_type=None)).get("models") or []
        for model in loaded:
            async with session.post(f"{root}/api/generate", json={"model": model.get("name"), "keep_alive": 0}) as response:
                await response.read()


async def _free_comfyui(comfyui_base_url: str) -> None:
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as session:
        async with session.post(f"{comfyui_base_url.rstrip('/')}/free", json={"unload_models": True, "free_memory": True}) as response:
            await response.read()


class GpuTurns:
    """Serialises LLM calls and ComfyUI jobs and has the other side unload when the turn changes."""

    def __init__(self, llm_base_url: str, comfyui_base_url: str) -> None:
        self.llm_base_url = llm_base_url
        self.comfyui_base_url = comfyui_base_url
        self._lock = asyncio.Lock()
        self._holder = ""

    @classmethod
    def between(cls, llm_base_url: str, comfyui_base_url: str) -> "GpuTurns | None":
        """Turn-taking is only needed when both servers are on this machine."""
        if is_local(llm_base_url) and is_local(comfyui_base_url):
            return cls(llm_base_url, comfyui_base_url)
        return None

    @asynccontextmanager
    async def _turn(self, side: str) -> AsyncIterator[None]:
        async with self._lock:
            if self._holder != side:
                try:
                    if side == "comfyui":
                        await _unload_ollama(self.llm_base_url)
                    else:
                        await _free_comfyui(self.comfyui_base_url)
                except Exception:
                    # Contention is slow, not wrong: carry on if the other side cannot be asked.
                    logging.debug("Could not ask the other GPU user to unload", exc_info=True)
                self._holder = side
            yield

    def comfyui_job(self):
        return self._turn("comfyui")

    def llm_call(self):
        return self._turn("llm")


class TurnTakingChatModel(BaseChatModel):
    """A chat model whose calls wait for, and hold, the LLM's turn on the GPU."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    inner: Any
    turns: Any

    @property
    def _llm_type(self) -> str:
        return "aimax-gpu-turns"

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        # Synchronous callers cannot wait on the async lock; the render path is asynchronous.
        return ChatResult(generations=[ChatGeneration(message=self.inner.invoke(messages, stop=stop))])

    async def _agenerate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        async with self.turns.llm_call():
            message = await self.inner.ainvoke(messages, stop=stop)
        return ChatResult(generations=[ChatGeneration(message=message)])
