"""Questions an automation asks on the card, read from the dynamic_assist_show event (pure: no homeassistant imports)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

NO_ANSWER = "no_answer"
DEFAULT_ANSWERS = ("yes", "no")
MAX_ANSWERS = 4
DEFAULT_TIMEOUT = 60
MAX_TIMEOUT = 600


# The card reads the same fields with the same limits (src: showEvent.ts). Change both together.
def _text(value: Any, limit: int) -> str:
    if isinstance(value, bool):  # a bare yes or no in YAML
        return "yes" if value else "no"
    return " ".join(str(value).split())[:limit].strip() if isinstance(value, (str, int, float)) else ""


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    answers: tuple[str, ...]
    timeout: float  # seconds, 0 for no limit
    users: tuple[str, ...]  # names or ids, empty for everyone

    def allows(self, user_id: str, name: str | None) -> bool:
        return not self.users or user_id.casefold() in self.users or (name or "").casefold() in self.users


def parse_question(data: Mapping[str, Any]) -> Question | None:
    text = _text(data["question"], 300) if isinstance(data.get("question"), str) else ""
    if not text:
        return None
    raw = data.get("answers")
    answers = [a for a in (_text(x, 40) for x in raw) if a] if isinstance(raw, list) else []
    timeout = data.get("close_after")
    valid = isinstance(timeout, (int, float)) and not isinstance(timeout, bool) and 0 <= timeout <= MAX_TIMEOUT
    users = data.get("user") or []
    return Question(
        id=_text(data.get("id"), 300) or text,
        text=text,
        answers=tuple(dict.fromkeys(answers))[:MAX_ANSWERS] or DEFAULT_ANSWERS,
        timeout=timeout if valid else DEFAULT_TIMEOUT,
        users=tuple(u.strip().casefold() for u in ([users] if isinstance(users, str) else users) if isinstance(u, str)),
    )
