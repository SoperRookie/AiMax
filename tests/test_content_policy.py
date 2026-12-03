"""The content rating decides what the planning prompts ask of the model."""

import os
import tempfile
import unittest
from unittest.mock import patch

from agent_runtime.prompts import PromptBuilder
from agent_runtime.session_index import SessionIndex
from agent_runtime.tools import build_builtin_registry
from agents.screenwriter import system_prompt_template_develop_story
from agents.storyboard_artist import system_prompt_template_design_storyboard
from utils.content_policy import ADULT_RULES, GUIDELINE_MARKER, content_guideline, content_rating, with_content_guideline


def _rating(value):
    return patch.dict(os.environ, {"AIMAX_CONTENT_RATING": value})


class ContentRatingTests(unittest.TestCase):
    def test_rating_defaults_to_general_and_ignores_unknown_values(self):
        with patch.dict(os.environ, {}, clear=True), patch("agent_runtime.config.load_agent_config", return_value={}):
            self.assertEqual(content_rating(), "general")
        with _rating("anything-goes"):
            self.assertEqual(content_rating(), "general")
        with _rating(" Adult "):
            self.assertEqual(content_rating(), "adult")

    def test_rating_can_come_from_the_config_file(self):
        with patch.dict(os.environ, {}, clear=True), patch("agent_runtime.config.load_agent_config", return_value={"content": {"rating": "adult"}}):
            self.assertEqual(content_rating(), "adult")

    def test_general_prompts_keep_the_original_restrictions(self):
        with _rating("general"):
            story = with_content_guideline(system_prompt_template_develop_story, "story")
            storyboard = with_content_guideline(system_prompt_template_design_storyboard, "storyboard")
        self.assertIn("positive, healthy", story)
        self.assertIn("substitute sensitive elements", storyboard)
        self.assertNotIn(GUIDELINE_MARKER, story + storyboard)

    def test_adult_prompts_drop_the_restrictions_but_keep_the_hard_rules(self):
        with _rating("adult"):
            story = with_content_guideline(system_prompt_template_develop_story, "story")
            storyboard = with_content_guideline(system_prompt_template_design_storyboard, "storyboard")
        for prompt in (story, storyboard):
            self.assertNotIn(GUIDELINE_MARKER, prompt)
            self.assertIn(ADULT_RULES, prompt)
        self.assertNotIn("positive, healthy", story)
        self.assertNotIn("substitute sensitive elements", storyboard)

    def test_every_rating_has_a_line_for_every_prompt(self):
        for kind in ("story", "storyboard", "agent"):
            for rating in ("general", "adult"):
                self.assertIsInstance(content_guideline(kind, rating), str)
        self.assertIn("18", ADULT_RULES)
        self.assertIn("real, identifiable person", ADULT_RULES)


class AgentPromptContentTests(unittest.TestCase):
    def _part_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            index = SessionIndex(tmp)
            builder = PromptBuilder(tmp, index, build_builtin_registry(tmp, index))
            return [part.id for part in builder.build_parts("hello")], builder.build_messages("hello")[0]["content"]

    def test_agent_prompt_states_the_rules_only_for_an_adult_deployment(self):
        with _rating("general"):
            ids, system = self._part_ids()
        self.assertNotIn("content.rating", ids)
        self.assertNotIn(ADULT_RULES, system)
        with _rating("adult"):
            ids, system = self._part_ids()
        self.assertIn("content.rating", ids)
        self.assertIn(ADULT_RULES, system)


if __name__ == "__main__":
    unittest.main()
