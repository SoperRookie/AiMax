# Some chat models (observed with gemini-flash-lite via the OpenAI-compatible
# endpoint) frequently emit a trailing comma before a closing `}`/`]` in
# structured JSON responses (e.g. `"variation_reason": "...",\n}`). That is
# invalid JSON, so PydanticOutputParser raises OutputParserException even
# though the payload is otherwise well-formed and semantically complete --
# and resampling burns LLM calls while often failing the same way again.
# Wrap PydanticOutputParser so a parse failure retries locally with trailing
# commas stripped before giving up.
import re
from typing import List, Optional

from langchain_core.exceptions import OutputParserException
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.outputs import Generation

_TRAILING_COMMA_RE = re.compile(r",(\s*[}\]])")


def strip_trailing_commas(text: str) -> str:
    return _TRAILING_COMMA_RE.sub(r"\1", text)


# Local reasoning models (observed with qwen3 on Ollama) sometimes write their
# thinking in front of the answer as plain text, with a stray `</think>` or no
# tag at all. The JSON that follows is complete, so cut the preamble off
# instead of failing the step.
_LINE_START_BRACE_RE = re.compile(r"^[ \t]*\{", re.MULTILINE)


def json_candidates(text: str) -> List[str]:
    """The places in `text` where the JSON answer may start, most likely first."""
    if "</think>" in text:
        text = text.rsplit("</think>", 1)[1]
    end = text.rfind("}")
    starts = [match.start() for match in _LINE_START_BRACE_RE.finditer(text)]
    first = text.find("{")
    if first != -1 and first not in starts:
        starts.append(first)
    candidates = []
    for start in starts[:8]:
        if start < end:
            candidate = strip_trailing_commas(text[start:end + 1])
            if candidate not in candidates:
                candidates.append(candidate)
    return candidates


class TrailingCommaTolerantPydanticOutputParser(PydanticOutputParser):
    """PydanticOutputParser that tolerates trailing commas and text around the JSON."""

    def parse_result(self, result: List[Generation], *, partial: bool = False):
        try:
            return super().parse_result(result, partial=partial)
        except OutputParserException:
            if not result:
                raise
            original = result[0].text
            attempts = [strip_trailing_commas(original)] + json_candidates(original)
            for cleaned_text in attempts:
                if cleaned_text == original:
                    continue
                try:
                    return super().parse_result([Generation(text=cleaned_text)], partial=partial)
                except OutputParserException:
                    continue
            raise
