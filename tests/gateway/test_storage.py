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
