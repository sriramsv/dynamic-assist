"""Home Assistant events of the card. Only admins may listen to or fire custom events from a browser, so these commands pass them on."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later

from .const import DOMAIN
from .questions import NO_ANSWER, Question, parse_question

EVENT_SHOW = f"{DOMAIN}_show"
EVENT_ANSWER = f"{DOMAIN}_answer"


class OpenQuestions:
    """The questions waiting for an answer. Each gets exactly one answer event: a tap, or no_answer when its time is up."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self._hass = hass
        self._open: dict[str, tuple[Question, CALLBACK_TYPE | None, dict[str, Any], float]] = {}
        entry.async_on_unload(hass.bus.async_listen(EVENT_SHOW, self._asked))
        entry.async_on_unload(self._stop)

    @callback
    def _asked(self, event: Event) -> None:
        if (question := parse_question(event.data)) is None:
            return
        self._take(question.id)  # asked again: the new one counts

        @callback
        def expired(_now: Any) -> None:
            self._take(question.id)
            self._fire(question, NO_ANSWER)

        timer = async_call_later(self._hass, question.timeout, expired) if question.timeout else None
        self._open[question.id] = (question, timer, dict(event.data), self._hass.loop.time() + question.timeout)

    @callback
    def still_open(self) -> list[dict[str, Any]]:
        """The show data of the open questions, oldest first, with the time that is left."""
        now = self._hass.loop.time()
        return [
            {**data, "close_after": max(1, round(until - now)) if question.timeout else 0}
            for question, _, data, until in self._open.values()
        ]

    @callback
    def answer(self, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> bool:
        """Whether the answer was accepted: the first valid one wins."""
        question = self._open.get(msg["question_id"], (None,))[0]
        if question is None or msg["answer"] not in question.answers or not question.allows(connection.user.id, connection.user.name):
            return False
        self._take(question.id)
        self._fire(question, msg["answer"], connection.context(msg))
        return True

    def _take(self, question_id: str) -> None:
        timer = self._open.pop(question_id, (None, None))[1]
        if timer:
            timer()

    def _fire(self, question: Question, answer: str, context: Any = None) -> None:
        self._hass.bus.async_fire(EVENT_ANSWER, {"id": question.id, "question": question.text, "answer": answer}, context=context)

    @callback
    def _stop(self) -> None:
        for question_id in list(self._open):
            self._take(question_id)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@callback
def ws_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Send the card what automations show, and the answers, so that other screens can close.

    A screen that opens late first gets the questions that are still open.
    """

    @callback
    def forward(event: Event) -> None:
        connection.send_event(msg["id"], {"type": event.event_type, "data": event.data})

    unsubs = [hass.bus.async_listen(name, forward) for name in (EVENT_SHOW, EVENT_ANSWER)]
    connection.subscriptions[msg["id"]] = lambda: [unsub() for unsub in unsubs]
    connection.send_result(msg["id"])
    if questions := hass.data.get(DOMAIN, {}).get("questions"):
        for data in questions.still_open():
            connection.send_event(msg["id"], {"type": EVENT_SHOW, "data": data, "again": True})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/answer", vol.Required("question_id"): str, vol.Required("answer"): str}
)
@callback
def ws_answer(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    questions = hass.data.get(DOMAIN, {}).get("questions")
    if questions is None or not questions.answer(connection, msg):
        connection.send_error(msg["id"], "not_open", "This question is no longer open")
        return
    connection.send_result(msg["id"])
