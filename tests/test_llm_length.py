"""The local model's answer is cut at two sentences, and the connection is closed so it stops generating."""

import json
import threading

from dronedesk.ai import MAX_SENTENCES, LocalAI
from dronedesk.config import AiConfig


class FakeResponse:
    def __init__(self, lines, log):
        self._lines, self.log = lines, log
        self.closed = False

    def __iter__(self):
        for line in self._lines:
            yield (json.dumps({"message": {"content": line}, "done": False}) + "\n").encode()
        yield (json.dumps({"message": {"content": ""}, "done": True}) + "\n").encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True
        self.log.append("closed")
        return False


def test_answer_stops_after_two_sentences_and_closes_the_stream(monkeypatch):
    log = []
    pieces = ["Дерево — это растение. ", "У него есть ствол. ", "Корни ", "держат его. ", "И ещё много слов. "] * 3
    monkeypatch.setattr("dronedesk.ai._open", lambda *a, **k: FakeResponse(pieces, log))
    ai = LocalAI(AiConfig())
    spoken = []
    answer = ai.ask("что такое дерево", spoken.append, threading.Event())
    assert len(spoken) == MAX_SENTENCES == 2
    assert spoken == ["Дерево — это растение.", "У него есть ствол."]
    assert "closed" in log  # the model is told to stop: no generation is wasted
    assert answer.startswith("Дерево — это растение.") and "держат" not in answer


def test_an_inline_tool_call_is_an_action_never_spoken(monkeypatch):
    # Seen on screen: the model answered web.youtube{"query": "крови музыка", "play": true}
    from dronedesk.ai import Proposal

    log = []
    pieces = ['web.youtube{"query": ', '"крови музыка", "play": true}']
    monkeypatch.setattr("dronedesk.ai._open", lambda *a, **k: FakeResponse(pieces, log))
    spoken = []
    answer = LocalAI(AiConfig()).ask("включи группа крови", spoken.append, threading.Event())
    assert spoken == []
    assert isinstance(answer, Proposal) and answer.tool == "web.youtube"
    assert answer.params == {"query": "крови музыка", "play": True}


def test_a_short_answer_is_untouched(monkeypatch):
    log = []
    monkeypatch.setattr("dronedesk.ai._open", lambda *a, **k: FakeResponse(["Привет! ", "Чем помочь?"], log))
    ai = LocalAI(AiConfig())
    spoken = []
    ai.ask("привет", spoken.append, threading.Event())
    assert spoken == ["Привет!", "Чем помочь?"]
