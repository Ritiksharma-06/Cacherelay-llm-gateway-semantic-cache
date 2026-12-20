"""Closed, non-sensitive FAQ catalog. No intent labels at serving time."""

import re
from pathlib import Path

from app.api.schemas import ChatRequest

WORKLOAD = "workspace-faq-v1"
try:
    QUESTIONS = frozenset(
        Path(__file__).with_name("faq_v1.txt").read_text(encoding="utf-8").splitlines()
    )
except (OSError, UnicodeError):
    QUESTIONS = frozenset()
TOKENS = re.compile(r"[vV]?\d+(?:\.\d+)*|[A-Za-z]+(?:'[a-z]+)?|[%$]")
OPENERS = {"How", "What", "Where", "Is", "Can", "Could", "Does", "Do", "I"}
PROTECTED = frozenset(
    "no not never cannot without except none neither nor denied forbidden disabled "
    "admin admins member members guests guest viewer editor owner read write "
    "mb gb tb kb mib gib bytes seconds minutes hours days weeks ms kg g km cm "
    "atlas beacon alice bob one two three four five six seven eight nine ten".split()
)


def eligible_faq(request: ChatRequest) -> bool:
    return (
        request.temperature == 0
        and request.top_p == 1
        and not request.stream
        and len(request.messages) == 1
        and request.messages[0].role == "user"
        and request.messages[0].content in QUESTIONS
    )


def signature(text: str) -> list[str]:
    # Preserve multiplicity, order and case (MB vs Mb). Only the closed
    # workload is supported. This is not general named-entity recognition.
    return [
        token
        for token in TOKENS.findall(text)
        if token not in OPENERS
        and (
            token.lower() in PROTECTED
            or token.endswith("n't")
            or not token.isalpha()
            or not token.islower()
        )
    ]


def accept(seed: str, query: str, score: float, threshold: float) -> bool:
    return (
        seed in QUESTIONS
        and query in QUESTIONS
        and 0 <= threshold <= score <= 1
        and signature(seed) == signature(query)
    )
