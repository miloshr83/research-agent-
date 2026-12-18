"""Command-line entrypoint for the AI-security research agent."""

import argparse
import logging
import os
from datetime import datetime, timezone

from src.digest import generate_digest
from src.deliver import deliver_digest, send_email_digest
from src.ingest import ingest
from src.triage import triage


def _sample_digest(date_str: str) -> str:
    return f"""# AI Security Research Digest — {date_str}

> **SAMPLE REPORT:** These illustrative headlines and findings are fictional examples, not real security advisories.

## Critical / Exploits
- **[SAMPLE] Prompt Boundary Confusion in a Hypothetical Agent** *(Example Research | Score 9/10)*: A fictional evaluation describes how a tool-using assistant might confuse quoted input with trusted control text. The example recommends testing explicit separation of user content from policy and tool instructions. **Why it matters:** Boundary confusion can cause unintended tool use if an application does not isolate untrusted input.

## Research & Jailbreaks
- **[SAMPLE] Measuring Robustness Against Multi-Turn Jailbreak Attempts** *(Example Lab | Score 8/10)*: This fictional study compares refusal consistency across short and multi-turn adversarial conversations. It reports that conversation history and paraphrasing can change model responses. **Why it matters:** Repeated evaluations help teams detect regressions before deploying model or prompt changes.

## Defenses
- **[SAMPLE] A Defense-in-Depth Checklist for Retrieval-Augmented Systems** *(Example Security Team | Score 8/10)*: This hypothetical checklist covers source validation, least-privilege retrieval, and output review for RAG applications. It emphasizes keeping retrieved documents separate from trusted instructions. **Why it matters:** Layered controls reduce the impact of malicious or misleading retrieved content.
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="AI security research feed agent")
    parser.add_argument(
        "command",
        choices=("ingest", "triage", "digest", "run-all", "test-email"),
        help="pipeline stage to execute",
    )
    parser.add_argument("--config", default="config.yaml", help="path to config.yaml")
    parser.add_argument("--sources", default="sources.yaml", help="path to sources.yaml")
    parser.add_argument("--to", help="email recipient for test-email")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.command == "test-email":
        date_str = datetime.now(timezone.utc).date().isoformat()
        recipient = args.to or os.getenv("EMAIL_TO") or "miloshrtesting1@gmail.com"
        sent = send_email_digest(
            date_str,
            _sample_digest(date_str),
            to_email=recipient,
            sample=True,
        )
        if not sent:
            raise SystemExit(1)
        return

    if args.command in {"ingest", "run-all"}:
        ingest(args.config, args.sources)
    if args.command in {"triage", "run-all"}:
        triage(args.config)
    if args.command in {"digest", "run-all"}:
        result = generate_digest(args.config)
        if result:
            output, markdown = result
            deliver_digest(output, markdown, args.config)


if __name__ == "__main__":
    main()
