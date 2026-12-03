"""With network.local_only on, a model service outside the local network is an error, not a request."""

import os
import unittest
from unittest.mock import patch

from agent_runtime import config
from agent_runtime.config import is_local_address


def _settings(env=None, file=None):
    """Run with exactly these environment variables and this agent.local.yaml content."""
    return patch.dict(os.environ, env or {}, clear=True), patch("agent_runtime.config.load_agent_config", return_value=file or {})


class LocalAddressTests(unittest.TestCase):
    def test_machine_and_private_network_addresses_are_local(self):
        for url in ("http://127.0.0.1:11434/v1", "http://localhost:8188", "http://[::1]:8188", "http://192.168.1.20:8188", "http://10.0.0.5/v1", "http://172.16.3.4", "http://gpu01:8188", "http://render.lan", "http://llm.internal/v1", "127.0.0.1:8188"):
            self.assertTrue(is_local_address(url), url)

    def test_public_addresses_are_not_local(self):
        for url in ("https://yunwu.ai/v1", "https://openrouter.ai/api/v1", "http://8.8.8.8", "https://127.0.0.1.example.com", "https://localhost.example.com/v1", "http://172.32.0.1", ""):
            self.assertFalse(is_local_address(url), url)

    def test_an_allowed_host_is_local(self):
        self.assertTrue(is_local_address("https://gpu01.example.co.jp/v1", ["gpu01.example.co.jp"]))
        self.assertFalse(is_local_address("https://other.example.co.jp/v1", ["gpu01.example.co.jp"]))


class LocalOnlyTests(unittest.TestCase):
    def test_off_by_default_and_hosted_addresses_pass(self):
        env, file = _settings()
        with env, file:
            self.assertFalse(config.local_only())
            self.assertEqual(config.llm_base_url(), config.DEFAULT_LLM_BASE_URL)

    def test_hosted_defaults_are_refused_when_nothing_is_configured(self):
        env, file = _settings({"AIMAX_LOCAL_ONLY": "1"})
        with env, file:
            for getter, setting in ((config.llm_base_url, "llm.base_url"), (config.image_base_url, "image.base_url"), (config.video_base_url, "video.base_url")):
                with self.assertRaisesRegex(RuntimeError, setting):
                    getter()
            # Nothing configured means in-process retrieval, which stays allowed.
            self.assertEqual(config.embedding_base_url(), "")
            self.assertEqual(config.reranker_base_url(), "")

    def test_local_services_pass_and_the_file_can_turn_it_on(self):
        env, file = _settings(file={
            "network": {"local_only": True, "allowed_hosts": ["gpu01.example.co.jp"]},
            "llm": {"base_url": "http://127.0.0.1:11434/v1"},
            "image": {"provider": "comfyui", "base_url": "http://192.168.1.20:8188", "workflow": "image.json"},
            "video": {"provider": "comfyui", "base_url": "https://gpu01.example.co.jp", "workflow": "video.json"},
        })
        with env, file:
            self.assertTrue(config.local_only())
            self.assertEqual(config.llm_base_url(), "http://127.0.0.1:11434/v1")
            self.assertEqual(config.image_provider(), "comfyui")
            self.assertEqual(config.comfyui_options("image")["base_url"], "http://192.168.1.20:8188")
            self.assertEqual(config.comfyui_options("video")["base_url"], "https://gpu01.example.co.jp")

    def test_a_hosted_address_is_refused_wherever_it_is_set(self):
        env, file = _settings({"AIMAX_LOCAL_ONLY": "true", "AIMAX_EMBEDDING_BASE_URL": "https://api.example.com/v1"}, {
            "llm": {"base_url": "http://127.0.0.1:11434/v1"},
            "image": {"provider": "comfyui", "base_url": "https://comfy.example.com"},
            "reranker": {"base_url": "https://api.siliconflow.cn/v1"},
        })
        with env, file:
            with self.assertRaisesRegex(RuntimeError, "image.base_url"):
                config.comfyui_options("image")
            with self.assertRaisesRegex(RuntimeError, "embedding.base_url"):
                config.embedding_base_url()
            with self.assertRaisesRegex(RuntimeError, "reranker.base_url"):
                config.reranker_base_url()

    def test_the_environment_can_turn_it_off_again(self):
        env, file = _settings({"AIMAX_LOCAL_ONLY": "0"}, {"network": {"local_only": True}})
        with env, file:
            self.assertFalse(config.local_only())

    def test_an_agent_cli_cannot_be_the_text_model(self):
        for env_values, file_values in (({"AIMAX_LLM_CLI": "claude"}, {}), ({}, {"llm": {"cli": "codex"}}), ({}, {"llm": {"command": ["my-cli", "--print"]}})):
            env, file = _settings({"AIMAX_LOCAL_ONLY": "1", **env_values}, file_values)
            with env, file, self.assertRaisesRegex(RuntimeError, "agent CLI"):
                config.llm_cli_command()
        env, file = _settings({"AIMAX_LOCAL_ONLY": "1"})
        with env, file:
            self.assertEqual(config.llm_cli_command(), [])


if __name__ == "__main__":
    unittest.main()
