"""The model sometimes writes its tool call as text. It must never be shown or spoken; a call it can run is run.

Real case (screenshot, 2026-10-28): the bubble said  web.youtube: {"query": "Crazy S Astra", "play": true}
"""

import pytest

from dronedesk.ai import LocalAI, Proposal, is_leak


@pytest.mark.parametrize("text", [
    'web.youtube: {"query": "Crazy S Astra", "play": true}',
    'web.youtube{"query": "x"}', 'web.search({"query": "x"})', "media.play", "Вот: web.youtube",
])
def test_a_tool_call_written_as_text_is_a_leak(text):
    assert is_leak(text)


def test_the_colon_form_becomes_the_call_it_says():
    assert LocalAI._leaked('web.youtube: {"query": "Crazy S Astra", "play": true}') == \
        Proposal("web.youtube", {"query": "Crazy S Astra", "play": True})


def test_ordinary_sentences_are_not_leaks():
    assert not is_leak("Дерево — это многолетнее растение.")
    assert not is_leak("Открываю ютуб.")


def test_a_word_the_user_asked_about_is_not_a_leak():
    answer = "JSON — это текстовый формат для обмена данными."
    assert is_leak(answer)  # unasked, the word comes from her instructions
    assert not is_leak(answer, "что такое json")
    assert is_leak('Отвечаю JSON: {"tool": "web.search"}', "что такое json")  # the call itself is still never said
