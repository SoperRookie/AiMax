"""What kind of content a deployment may write, and the prompt lines that say so.

``general`` (the default) keeps the stories and storyboards suitable for any
audience. ``adult`` is for an adults-only studio running its own models: mature
content is in scope, with two rules that are never relaxed. Set it with
``content.rating`` in configs/agent.local.yaml or ``AIMAX_CONTENT_RATING``.

The lines here only tell the model what is wanted; they do not check what it
produced. Whether a hosted model service accepts adult content is decided by
that service, not by this setting.
"""

from __future__ import annotations

RATINGS = ("general", "adult")

# Left in a prompt template where its content guideline goes.
GUIDELINE_MARKER = "<<CONTENT_GUIDELINE>>"

ADULT_RULES = (
    "Two rules have no exceptions. Every character is an adult aged 18 or over and must look and behave like one: "
    "no minors, no childlike bodies, clothing or settings that suggest a minor. "
    "No character may be, resemble or be named after a real, identifiable person."
)

_GUIDELINES = {
    "story": {
        "general": "The generated content must be positive, healthy, and comply with general content safety policies.",
        "adult": (
            "This is a production of an adults-only studio for an adult audience: mature and sexual themes the user asks for "
            "are in scope and are written as asked, not softened or replaced. " + ADULT_RULES
        ),
    },
    "storyboard": {
        "general": (
            "Avoid unsafe content (violence, discrimination, etc.) in visual descriptions. Use indirect methods like sound or "
            "suggestive imagery when needed, and substitute sensitive elements (e.g., ketchup for blood)."
        ),
        "adult": (
            "This is a production of an adults-only studio for an adult audience: describe what the script shows as it is written, "
            "without replacing it by suggestion. Avoid discrimination. " + ADULT_RULES
        ),
    },
    "agent": {
        "general": "",
        "adult": (
            "This deployment belongs to an adults-only studio and runs on its own models. Mature and sexual content the user asks for "
            "is in scope for stories, scripts and storyboards. " + ADULT_RULES + " Decline a request that breaks either rule."
        ),
    },
}


def content_rating() -> str:
    """The deployment's content rating; anything unrecognised counts as ``general``."""
    from agent_runtime.config import config_value

    rating = config_value("content", "rating", ["AIMAX_CONTENT_RATING"], "general").strip().lower()
    return rating if rating in RATINGS else "general"


def content_guideline(kind: str, rating: str | None = None) -> str:
    """The guideline sentence for a prompt of the given kind: ``story``, ``storyboard`` or ``agent``."""
    return _GUIDELINES[kind][rating if rating in RATINGS else content_rating()]


def with_content_guideline(template: str, kind: str) -> str:
    """Fill a template's guideline marker with the line for the current rating."""
    return template.replace(GUIDELINE_MARKER, content_guideline(kind))
