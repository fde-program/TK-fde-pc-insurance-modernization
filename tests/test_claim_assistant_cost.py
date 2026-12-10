"""Day 4: what the claim assistant sends, what it costs, and how its output is guarded."""

from __future__ import annotations

from app.modernization.claim_assistant import (
    BEDROCK_CACHE_POINT,
    SYSTEM_PROMPT,
    bedrock_request,
    claude_request,
)
from app.modernization.claim_context import build_claim_packet


def _packet(app, claim_number="JVM-CL-260014"):
    return build_claim_packet(app.state.repositories, claim_number)


def test_bedrock_request_puts_cache_boundaries_after_the_stable_parts(app):
    sent = bedrock_request("m", _packet(app), "When did the wind begin?")
    assert sent["system"] == [{"text": SYSTEM_PROMPT}, BEDROCK_CACHE_POINT]
    content = sent["messages"][0]["content"]
    assert content[0]["text"].startswith("<claim_packet>")
    assert content[1] == BEDROCK_CACHE_POINT
    # The question is the only volatile part, and it comes after the last boundary.
    assert content[2] == {"text": "<question>When did the wind begin?</question>"}


def test_cached_prefix_is_byte_identical_across_questions_and_time(app):
    first = bedrock_request("m", _packet(app), "When did the wind begin?")
    second = bedrock_request("m", _packet(app), "What is the deductible?")
    assert first["system"] == second["system"]
    assert first["messages"][0]["content"][:2] == second["messages"][0]["content"][:2]
    # The system prompt is the same for every claim, so it is shared across the whole desk.
    other = bedrock_request("m", _packet(app, "JVM-CL-250902"), "When did the wind begin?")
    assert other["system"] == first["system"]


def test_claude_request_marks_the_same_two_boundaries(app):
    sent = claude_request("m", _packet(app), "When did the wind begin?")
    assert sent["system"][0]["cache_control"] == {"type": "ephemeral"}
    packet_block, question_block = sent["messages"][0]["content"]
    assert packet_block["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in question_block
