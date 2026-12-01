import asyncio
import os
import unittest
from unittest.mock import patch

from langchain_community.vectorstores import FAISS

from agent_runtime import aimax_adapters
from agent_runtime import config as agent_config
from agent_runtime.cli_chat_model import CliChatModel
from agent_runtime.local_retrieval import FallbackEmbeddings, LexicalEmbeddings, PassThroughReranker
from tools.reranker_bge_silicon_api import RerankerBgeSiliconapi

PASSAGES = [
    "林小枫蹲在路边拉开那个名牌包，里面是一沓现金和一张导演的名片。",
    "奶奶去世以后，他一个人住在出租屋里，深夜打工回来就吃泡面。",
    "一辆跑车失控冲上了人行道，行人尖叫着四散奔逃。",
    "The old cat dusted the nameless book under the brass lamp in the bookshop.",
]


class LexicalEmbeddingsTests(unittest.TestCase):
    def test_passages_sharing_wording_are_found_first(self):
        store = FAISS.from_texts(texts=PASSAGES, embedding=LexicalEmbeddings())
        self.assertEqual(store.similarity_search("跑车失控，行人四散", k=1)[0].page_content, PASSAGES[2])
        self.assertEqual(store.similarity_search("名牌包里的现金和名片", k=1)[0].page_content, PASSAGES[0])
        self.assertEqual(store.similarity_search("the cat and the book in the bookshop", k=1)[0].page_content, PASSAGES[3])

    def test_vectors_are_stable_and_normalised(self):
        first, second = LexicalEmbeddings().embed_query(PASSAGES[0]), LexicalEmbeddings().embed_query(PASSAGES[0])
        self.assertEqual(first, second)
        self.assertAlmostEqual(sum(value * value for value in first), 1.0)
        self.assertEqual(sum(LexicalEmbeddings().embed_query("")), 0.0)


class FallbackTests(unittest.TestCase):
    def test_an_unreachable_service_switches_to_lexical_vectors_for_good(self):
        class Down:
            calls = 0

            def embed_documents(self, texts):
                Down.calls += 1
                raise ConnectionError("refused")

            embed_query = embed_documents

        embeddings = FallbackEmbeddings(Down())
        with self.assertLogs(level="WARNING"):
            store = FAISS.from_texts(texts=PASSAGES, embedding=embeddings)
        self.assertEqual(store.similarity_search("奶奶去世，出租屋，泡面", k=1)[0].page_content, PASSAGES[1])
        self.assertEqual(Down.calls, 1)

    def test_a_working_service_is_used(self):
        class Up:
            def embed_documents(self, texts):
                return [[1.0, 0.0] for _ in texts]

        self.assertEqual(FallbackEmbeddings(Up()).embed_documents(["a"]), [[1.0, 0.0]])

    def test_pass_through_reranker_keeps_the_closest_matches(self):
        pairs = asyncio.run(PassThroughReranker()(documents=list("abcdefgh"), query="q", top_n=10))
        self.assertEqual(pairs, [(letter, 1.0) for letter in "abcde"])
        self.assertEqual(asyncio.run(PassThroughReranker()(documents=["a"], query="q", top_n=10)), [("a", 1.0)])


class NovelPipelineConfigTests(unittest.TestCase):
    def build(self, payload, env=None):
        with patch.object(agent_config, "load_agent_config", lambda workspace_root=".": payload), patch.dict(os.environ, env or {}, clear=True):
            return aimax_adapters._build_embedding_model(), aimax_adapters._build_reranker(), aimax_adapters._novel_agents("planning")

    def test_novel_planning_needs_no_embedding_or_reranker_service(self):
        embeddings, reranker, agents = self.build({"llm": {"api_key": "k", "base_url": "http://127.0.0.1:1/v1", "model": "m"}})
        self.assertIsInstance(embeddings, LexicalEmbeddings)
        self.assertIsInstance(reranker, PassThroughReranker)
        self.assertEqual(sorted(agents), ["event_extractor", "global_information_planner", "novel_compressor", "scene_extractor"])
        self.assertFalse(any(isinstance(agent.chat_model, CliChatModel) for agent in agents.values()))

    def test_configured_services_are_used(self):
        embeddings, reranker, _ = self.build({
            "llm": {"api_key": "k"},
            "embedding": {"api_key": "e", "base_url": "http://127.0.0.1:1/v1", "model": "bge-m3"},
            "reranker": {"api_key": "r", "base_url": "http://127.0.0.1:1"},
        })
        self.assertIsInstance(embeddings, FallbackEmbeddings)
        self.assertIsInstance(reranker, RerankerBgeSiliconapi)

    def test_a_cli_brain_does_the_novel_text_work_without_an_api_key(self):
        _, _, agents = self.build({"llm": {"command": ["my-cli", "--print"]}})
        for agent in agents.values():
            self.assertIsInstance(agent.chat_model, CliChatModel)
        with self.assertRaisesRegex(RuntimeError, "required for novel planning"):
            self.build({"llm": {}})


if __name__ == "__main__":
    unittest.main()
