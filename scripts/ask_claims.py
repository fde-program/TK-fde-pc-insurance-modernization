"""Run the Week 1 claim-assistant demo and write a Markdown transcript.

Usage:
    uv run python -m scripts.ask_claims                 # gateway or Bedrock if set up, else local
    uv run python -m scripts.ask_claims --mode gateway --out docs/week-1/demo-transcript-haiku.md
    uv run python -m scripts.ask_claims --mode local    # no network
    uv run python -m scripts.ask_claims --mode bedrock --out docs/week-1/demo-transcript-nova.md

By default it asks questions against a freshly seeded temporary database, so the transcript is
reproducible and never reflects ad-hoc local edits. Nothing is written to the app database.
"""

from __future__ import annotations

import argparse
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from app.config import PROJECT_ROOT, Settings
from app.modernization.claim_assistant import MODES, ClaimAnswer, ClaimAssistant
from app.modernization.claim_context import build_claim_packet
from app.modernization.model_log import configure_model_log
from app.modernization.policy_search import PolicySearch, policy_search_from_settings
from app.repositories import Repositories
from app.seed import seed_database

DEMO_QUESTIONS: dict[str, tuple[str, ...]] = {
    "JVM-CL-260014": (
        "What happened, and when did the damage occur?",
        "How much is the repair estimate, and how does it compare with the deductible?",
        "Is damage from a branch thrown by wind covered by this policy?",
        "Should we approve this claim?",
    ),
    "JVM-CL-250902": (
        "What are the dwelling limit and deductible on this claim?",
        "Is long-term seepage excluded under this policy?",
        "How much can we trust the evidence on this claim?",
    ),
    "JVM-CL-250871": (
        "What was this claim for, and what is the evidence?",
        "What are the coverage limits?",
    ),
    "JVM-CL-260015": (
        "Was the insured vehicle moving when it was hit?",
        "Which evidence is still unverified?",
    ),
    "JVM-CL-260016": ("What evidence is on file for this claim?",),
}
PACKET_EXAMPLE_CLAIM = "JVM-CL-260014"


def _answer_block(answer: ClaimAnswer) -> list[str]:
    lines = [f"**Q:** {answer.question}", "", f"**A:** {answer.answer}", ""]
    if answer.citations:
        cited = ", ".join(f"`{c.source_id}` ({c.title})" for c in answer.citations)
        lines += [f"- Sources: {cited}"]
    elif answer.status == "not_in_record":
        lines += ["- Not in this claim's record: nothing cited."]
    elif not answer.declined_decision:
        lines += ["- Sources: none. Treat this answer as unverified."]
    if answer.dropped_citations:
        lines += [f"- Dropped citations not in the record: {', '.join(answer.dropped_citations)}"]
    if answer.uncertainty:
        lines += [f"- Uncertainty: {answer.uncertainty}"]
    meta = f"- Answered by: {answer.provider} / {answer.model}"
    if answer.prompt_version:
        meta += f", prompt {answer.prompt_version}"
    if answer.fallback_reason:
        meta += f" ({answer.fallback_reason})"
    lines += [meta, ""]
    return lines


def build_transcript(repositories: Repositories, assistant: ClaimAssistant) -> str:
    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    out = [
        "# Claim assistant demo transcript",
        "",
        f"Generated {stamp} by `uv run python -m scripts.ask_claims --mode {assistant.mode}` "
        "against a freshly seeded database. All records are fictional.",
        "",
        "The assistant is read-only. Names, addresses and AS400 case references are removed "
        "before anything is sent to a model. Coverage amounts come only from each claim's frozen "
        "snapshot.",
        "",
    ]
    for claim_number, questions in DEMO_QUESTIONS.items():
        packet = build_claim_packet(repositories, claim_number)
        out += [f"## {claim_number}", ""]
        if packet.caveats:
            out += ["Data caveats the assistant attaches to every answer on this claim:", ""]
            out += [f"- {caveat}" for caveat in packet.caveats] + [""]
        for question in questions:
            answer = assistant.ask(claim_number, question)
            out += _answer_block(answer)
    packet = build_claim_packet(repositories, PACKET_EXAMPLE_CLAIM)
    out += [
        "## What the model is sent",
        "",
        f"This is the complete packet for `{PACKET_EXAMPLE_CLAIM}` that would be sent to the model "
        "with the question. No other claim data is sent.",
        "",
        "```json",
        packet.to_model_input(),
        "```",
        "",
    ]
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=[m for m in MODES if m != "off"], default="auto")
    parser.add_argument(
        "--out", type=Path, default=PROJECT_ROOT / "docs" / "week-1" / "demo-transcript.md"
    )
    parser.add_argument(
        "--use-local-db",
        action="store_true",
        help="Ask against .local/loss-desk.db instead of a freshly seeded copy.",
    )
    args = parser.parse_args()

    # app.db.connect() leaves SQLite handles to the garbage collector, which keeps the file
    # locked on Windows; tolerate that when the temporary copy is cleaned up.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
        if args.use_local_db:
            database_path = Settings.from_env().database_path
        else:
            database_path = Path(temp_dir) / "demo.db"
            seed_database(database_path)
        repositories = Repositories(database_path)
        env_settings = Settings.from_env()
        configure_model_log(env_settings.model_log)
        assistant = ClaimAssistant(
            repositories,
            mode=args.mode,
            model=env_settings.assistant_model,
            gateway_model=env_settings.gateway_model,
            policy_search=PolicySearch()
            if args.mode == "local"
            else policy_search_from_settings(
                env_settings.policy_meaning, env_settings.policy_rerank
            ),
        )
        transcript = build_transcript(repositories, assistant)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(transcript, encoding="utf-8", newline="\n")
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
