from __future__ import annotations

import base64

import pytest

from minebrew.gateway.storage import SessionStore


def _save_image(store: SessionStore, url: str) -> None:
    content = [{"type": "text", "text": "see"}, {"type": "image_url", "image_url": {"url": url}}]
    store.save_message(
        "sk-1", {"messages": [{"role": "user", "content": content}]}, {}, model_requested=None, model_used=None,
        api_type="openai_chat",
    )


def _store(tmp_path) -> SessionStore:
    store = SessionStore(artifact_root=tmp_path / "artifacts")
    store.create_session("sk-1", task_id="t", metadata={})
    return store


def test_a_data_image_is_stored_once_and_each_record_points_at_it(tmp_path):
    store = _store(tmp_path)
    url = "data:image/png;base64," + base64.b64encode(b"png bytes").decode()

    _save_image(store, url)
    _save_image(store, url)

    records = store.load_completion_session("sk-1").completions
    (stored,) = (tmp_path / "artifacts").rglob("media-*")
    assert stored.read_bytes() == b"png bytes"
    assert [record.media_paths for record in records] == [[str(stored)]] * 2
    assert records[1].request["messages"][0]["content"][1]["image_url"]["url"] == stored.as_uri()


@pytest.mark.parametrize("form", ["{path}", "file://{path}"])
def test_an_image_url_naming_a_host_file_is_refused_and_nothing_is_stored(tmp_path, form):
    secret = tmp_path / "host_secret.txt"
    secret.write_text("secret")
    store = _store(tmp_path)

    with pytest.raises(ValueError, match="neither a data: image nor http"):
        _save_image(store, form.format(path=secret))

    assert store.load_completion_session("sk-1").completions == []
    assert not (tmp_path / "artifacts").exists()


def _turn(store: SessionStore, messages: list, prompt_ids: list[int], **routed) -> None:
    store.save_message(
        "sk-1", {"messages": messages}, {"prompt_token_ids": prompt_ids, "choices": [{}]}, model_requested=None,
        model_used=None, api_type="openai_chat", **routed,
    )


def test_a_request_asks_for_routed_experts_from_the_end_of_the_longest_turn_it_continues(tmp_path):
    store = _store(tmp_path)
    user, answer, tool = ({"role": role, "content": role} for role in ("user", "assistant", "tool"))
    assert store.routed_parent("sk-1", [user]) == (None, 0)
    _turn(store, [user], list(range(20)))
    _turn(store, [user, answer, tool], list(range(50)))
    first, second = (record.completion_id for record in store.load_completion_session("sk-1").completions)

    # The last 16 tokens of a prompt are asked for again: a request may go on from before the template's
    # opening of the answer.
    assert store.routed_parent("sk-1", [user, answer, tool, answer, tool]) == (second, 34)
    assert store.routed_parent("sk-1", [user, answer, {"role": "tool", "content": "other"}]) == (first, 4)
    assert store.routed_parent("sk-1", [{"role": "user", "content": "new"}]) == (None, 0)
    assert store.routed_parent("sk-1", [user]) == (first, 4)  # the same request again holds the same prompt


def test_a_turn_keeps_its_parent_only_while_its_prompt_holds_the_parents_tokens(tmp_path):
    store = _store(tmp_path)
    user, answer = ({"role": role, "content": role} for role in ("user", "assistant"))
    _turn(store, [user], list(range(20)), routed_experts="rows of the first turn")
    parent = store.load_completion_session("sk-1").completions[0].completion_id

    # A request that goes on with a user turn has other tokens where the parent's prompt opened the answer.
    _turn(store, [user, answer], [0, 1, 2, 3, 90, 91, 92], routed_experts="rows", routed_parent=parent)
    _turn(store, [user, answer], [0, 1, 2, 90, 91, 92, 93], routed_experts="rows", routed_parent=parent)

    _, kept, dropped = store.load_completion_session("sk-1").completions
    assert (kept.routed_from, kept.routed_parent, kept.routed_experts) == (4, parent, "rows")
    assert (dropped.routed_from, dropped.routed_parent) == (4, None)
