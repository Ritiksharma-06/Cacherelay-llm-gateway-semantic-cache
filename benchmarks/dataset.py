"""Authoring source for the synthetic workspace product FAQ, revision 1."""

import csv
from collections.abc import Iterator
from itertools import combinations, product
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "benchmarks/faq_v1.csv"
CATALOG = ROOT / "app/cache/faq_v1.txt"

# Each area has two distinct documentation procedures and two ways to
# describe each. Entire areas, including all contrasts, stay in one split.
TUNE = {
    "reports": ("export a report", "download a report", "import a report", "upload a report"),
    "projects": (
        "archive a project",
        "move a project to the archive",
        "restore a project",
        "recover an archived project",
    ),
    "alerts": ("enable alerts", "turn alerts on", "disable alerts", "turn alerts off"),
    "boards": ("create a board", "make a new board", "delete a board", "remove a board"),
    "files": ("compress a file", "zip a file", "extract a file", "unzip a file"),
    "teams": ("join a team", "become a team member", "leave a team", "quit a team"),
    "messages": (
        "pin a message",
        "stick a message to the top",
        "unpin a message",
        "remove a message pin",
    ),
    "charts": ("copy a chart", "duplicate a chart", "move a chart", "relocate a chart"),
    "tickets": (
        "close a ticket",
        "mark a ticket closed",
        "reopen a ticket",
        "open a closed ticket again",
    ),
    "templates": (
        "rename a template",
        "change a template name",
        "edit template content",
        "modify the contents of a template",
    ),
    "folders": ("lock a folder", "apply a folder lock", "unlock a folder", "remove a folder lock"),
    "contacts": (
        "block a contact",
        "add a contact to the block list",
        "unblock a contact",
        "remove a contact from the block list",
    ),
    "comments": (
        "hide a comment",
        "conceal a comment",
        "show a hidden comment",
        "unhide a comment",
    ),
    "invoices": (
        "print an invoice",
        "send an invoice to a printer",
        "email an invoice",
        "send an invoice by email",
    ),
    "events": ("schedule an event", "set up an event", "cancel an event", "call off an event"),
    "notes": (
        "share a note",
        "grant access to a note",
        "stop sharing a note",
        "revoke access to a note",
    ),
}
HELD = {
    "backups": ("start a backup", "begin a backup", "stop a backup", "halt a backup"),
    "channels": (
        "mute a channel",
        "silence a channel",
        "unmute a channel",
        "restore sound for a channel",
    ),
    "documents": (
        "sign a document",
        "add a signature to a document",
        "verify a document signature",
        "check a signature on a document",
    ),
    "webhooks": (
        "test a webhook",
        "send a webhook test",
        "rotate a webhook secret",
        "replace a webhook secret",
    ),
    "tasks": (
        "assign a task",
        "set the assignee of a task",
        "unassign a task",
        "clear the assignee of a task",
    ),
    "releases": (
        "publish a release",
        "make a release public",
        "withdraw a release",
        "retract a published release",
    ),
    "rules": ("pause a rule", "suspend a rule", "resume a rule", "reactivate a paused rule"),
    "views": ("save a view", "store a view", "load a view", "open a saved view"),
    "tables": (
        "sort table rows",
        "reorder table rows by value",
        "filter table rows",
        "restrict which table rows are shown",
    ),
    "forms": ("preview a form", "see a form preview", "submit a form", "send in a form"),
    "drafts": (
        "encrypt a draft",
        "apply encryption to a draft",
        "decrypt a draft",
        "remove encryption from a draft",
    ),
    "requests": ("approve a request", "accept a request", "reject a request", "decline a request"),
    "links": (
        "shorten a link",
        "make a link shorter",
        "expand a short link",
        "get the full address of a short link",
    ),
    "labels": (
        "merge labels",
        "combine labels into one",
        "split a label",
        "divide a label into two",
    ),
    "archives": (
        "validate an archive",
        "check archive integrity",
        "repair an archive",
        "fix a damaged archive",
    ),
    "widgets": (
        "resize a widget",
        "change the size of a widget",
        "reposition a widget",
        "change the position of a widget",
    ),
}


class Pair(NamedTuple):
    split: str
    area: str
    kind: str
    equivalent: int
    mandatory: int
    seed: str
    query: str


def variants(primary: str, alternative: str) -> list[str]:
    return [
        f"How do I {primary}?",
        f"What are the steps to {primary}?",
        f"How can I {alternative}?",
        f"Could you explain how to {alternative}?",
    ]


def pairs() -> Iterator[Pair]:
    for split, groups in [("tune", TUNE), ("held", HELD)]:
        for area, (a, b, c, d) in groups.items():
            left, right = variants(a, b), variants(c, d)
            for intent in (left, right):
                for seed, query in combinations(intent, 2):
                    yield Pair(split, area, "paraphrase", 1, 0, seed, query)
            for seed, query in product(left, right):
                yield Pair(split, area, "objective", 0, 0, seed, query)
            for kind, seed, query in [
                ("negation", f"Can guests {a}?", f"Can guests not {a}?"),
                ("permission", f"Can admins {a}?", f"Can members {a}?"),
                ("version", f"How do I {a} in v1.2?", f"How do I {a} in v1.3?"),
                ("entity", f"How do I {a} in Atlas?", f"How do I {a} in Beacon?"),
                ("number", f"Is the quota for {area} 10 GB?", f"Is the quota for {area} 100 GB?"),
                ("unit", f"Is the quota for {area} 5 MB?", f"Is the quota for {area} 5 GB?"),
                ("name", f"Can Alice {a} in the demo?", f"Can Bob {a} in the demo?"),
            ]:
                yield Pair(split, area, kind, 0, 1, seed, query)


if __name__ == "__main__":
    rows = list(pairs())
    with DATA.open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(Pair._fields)
        writer.writerows(rows)
    questions = {text for row in rows for text in (row.seed, row.query)}
    CATALOG.write_text("".join(q + "\n" for q in sorted(questions)), encoding="utf-8", newline="\n")
