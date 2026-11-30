import asyncio
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage

from agent_runtime import gpu_turns
from agent_runtime.cli_chat_model import CliChatModel
from agent_runtime.gpu_turns import GpuTurns, TurnTakingChatModel


class FakeModel:
    def __init__(self, log):
        self.log = log

    async def ainvoke(self, messages, stop=None):
        self.log.append("llm start")
        await asyncio.sleep(0.01)
        self.log.append("llm end")
        return AIMessage(content="ok")


class GpuTurnsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.log = []

        async def unload_ollama(url):
            self.log.append(f"unload ollama {url}")

        async def free_comfyui(url):
            self.log.append(f"free comfyui {url}")

        for name, fake in (("_unload_ollama", unload_ollama), ("_free_comfyui", free_comfyui)):
            patcher = patch.object(gpu_turns, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.turns = GpuTurns("http://127.0.0.1:11434/v1", "http://127.0.0.1:8188")

    def test_only_two_local_servers_need_turns(self):
        self.assertIsNotNone(GpuTurns.between("http://localhost:11434/v1", "http://127.0.0.1:8188"))
        self.assertIsNone(GpuTurns.between("https://openrouter.ai/api/v1", "http://127.0.0.1:8188"))
        self.assertIsNone(GpuTurns.between("http://127.0.0.1:11434/v1", "https://comfy.example.com"))

    async def test_the_other_side_unloads_only_when_the_turn_changes_hands(self):
        async with self.turns.comfyui_job():
            self.log.append("job 1")
        async with self.turns.comfyui_job():
            self.log.append("job 2")
        async with self.turns.llm_call():
            self.log.append("call 1")
        async with self.turns.llm_call():
            self.log.append("call 2")
        async with self.turns.comfyui_job():
            self.log.append("job 3")
        self.assertEqual(self.log, [
            "unload ollama http://127.0.0.1:11434/v1", "job 1", "job 2",
            "free comfyui http://127.0.0.1:8188", "call 1", "call 2",
            "unload ollama http://127.0.0.1:11434/v1", "job 3",
        ])

    async def test_llm_calls_and_comfyui_jobs_never_overlap(self):
        model = TurnTakingChatModel(inner=FakeModel(self.log), turns=self.turns)

        async def job():
            async with self.turns.comfyui_job():
                self.log.append("job start")
                await asyncio.sleep(0.01)
                self.log.append("job end")

        await asyncio.gather(job(), model.ainvoke("pick a reference"), job(), model.ainvoke("again"))
        work = [entry for entry in self.log if entry.endswith(("start", "end"))]
        self.assertEqual(len(work), 8)
        for index in range(0, 8, 2):
            self.assertEqual(work[index].split()[0], work[index + 1].split()[0])
            self.assertTrue(work[index].endswith("start") and work[index + 1].endswith("end"))

    async def test_a_failed_unload_does_not_stop_the_work(self):
        async def broken(url):
            raise OSError("connection refused")

        with patch.object(gpu_turns, "_unload_ollama", broken):
            async with self.turns.comfyui_job():
                self.log.append("job ran")
        self.assertEqual(self.log, ["job ran"])

    async def test_adapter_wraps_a_local_api_model_but_not_a_cli_brain(self):
        from agent_runtime.aimax_adapters import _with_gpu_turns

        inner = FakeModel(self.log)
        self.assertIs(_with_gpu_turns(inner, None), inner)
        self.assertIsInstance(_with_gpu_turns(inner, self.turns), TurnTakingChatModel)
        cli = CliChatModel(command=["some-cli"])
        self.assertIs(_with_gpu_turns(cli, self.turns), cli)


if __name__ == "__main__":
    unittest.main()
