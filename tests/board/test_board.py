# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""The board's file contract (what trainers write is what the server returns) and two checks of the page's files."""

import json
import math
import os
import re
import shutil
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import pytest

from minebrew import board
from minebrew.board import mock, server


def _run(path):
    [(key, label)] = server.find_runs([path]).items()
    run = server.Run(Path(key), label)
    run.refresh()
    return run


def _get(base, path):
    with urllib.request.urlopen(base + path) as response:
        return json.loads(response.read())


def test_metrics_round_trip(tmp_path):
    run_dir = board.init(tmp_path / "exp", kind="rl", config=SimpleNamespace(ckpt=SimpleNamespace(max_mem=math.inf)))
    board.log(run_dir, 1, {"loss": 1.0, "reward": 0.2, "note": "text", "bad": math.nan}, time=100.0)
    board.log(run_dir, 2, {"loss": 0.5}, time=200.0)
    board.log(run_dir, 1, {"loss": 0.9}, time=300.0)  # a resumed run re-logs step 1: the later record wins

    run = _run(tmp_path)
    status = run.status()
    assert (status["key"], status["label"], status["kind"], status["step"]) == (str(run_dir), "exp", "rl", 2)
    assert sorted(run.series) == ["bad", "loss", "reward"]
    loss = run.metrics(["loss"])["loss"]
    assert loss == {"steps": [1, 2], "times": [300.0, 200.0], "values": [0.9, 0.5]}
    assert run.metrics(["bad"])["bad"]["values"] == [None]
    assert run.info()["config"] == {"ckpt": {"max_mem": "Infinity"}}  # still valid JSON for the browser


def test_resume_keeps_start(tmp_path):
    first = json.loads((board.init(tmp_path, kind="rl", config={}) / "run.json").read_text())["start"]
    assert json.loads((board.init(tmp_path, kind="rl", config={"x": 1}) / "run.json").read_text())["start"] == first


@pytest.mark.parametrize("left", ["", '{"kind": "x"}'])  # a write cut short by a kill or a full disk; no start
def test_resume_over_an_unreadable_run_json(tmp_path, left):
    (tmp_path / "run.json").write_text(left)
    assert json.loads((board.init(tmp_path, kind="rl", config={}) / "run.json").read_text())["start"] > 0


def test_partial_line_waits_for_newline(tmp_path):
    board.init(tmp_path, kind="rl", config={})
    board.log(tmp_path, 1, {"loss": 1.0})
    run = _run(tmp_path)
    with open(tmp_path / "metrics.jsonl", "a") as file:
        file.write('{"step": 2, "time": 1.0, "loss"')
    run.refresh()
    assert run.metrics(["loss"])["loss"]["steps"] == [1]
    with open(tmp_path / "metrics.jsonl", "a") as file:
        file.write(": 0.5}\n")
    run.refresh()
    assert run.metrics(["loss"])["loss"]["values"] == [1.0, 0.5]


def test_a_line_that_does_not_parse_is_skipped(tmp_path):
    board.init(tmp_path, kind="rl", config={})
    for name, write in (
        ("metrics.jsonl", lambda at: board.log(tmp_path, at, {"loss": 1.0})),
        ("hardware.jsonl", lambda at: board.log_hardware(tmp_path, [], time=at)),
    ):
        write(1)
        with open(tmp_path / name, "a") as file:
            file.write('{"step": 2, "time": 2.0, "lo')  # a writer killed in the middle of a line
        write(2)  # lands on the torn line
        write(3)
    run = _run(tmp_path)
    assert run.metrics(["loss"])["loss"]["steps"] == [1, 3]
    assert run.hardware()["times"] == [1, 3]


def test_hardware_means_per_role(tmp_path, monkeypatch):
    board.init(tmp_path, kind="rl", config={})
    gpu = lambda index, role, util, mem: {
        "node": "n0",
        "index": index,
        "role": role,
        "util": util,
        "mem": mem,
        "total": 80.0,
    }
    for t in range(4):
        board.log_hardware(
            tmp_path,
            [gpu(0, "train", 10 * t, 40.0), gpu(1, "rollout", 90.0, 70.0), gpu(2, "rollout", 70.0, 50.0)],
            time=t,
        )
    monkeypatch.setattr(server, "_MAX_POLLS", 2)
    hardware = _run(tmp_path).hardware()
    assert hardware["times"] == [1, 3]
    assert hardware["roles"]["train"]["util"] == [5.0, 25.0]  # polls averaged in buckets of two
    assert hardware["roles"]["rollout"] == {"util": [80.0, 80.0], "mem": [60.0, 60.0]}
    assert [g["index"] for g in hardware["gpus"]] == [0, 1, 2]


def test_samples_link_sessions(tmp_path):
    rollouts = tmp_path / "rollouts"
    board.init(tmp_path, kind="rl", config={}, rollouts=rollouts)
    board.log_samples(
        tmp_path, 3, [{"task": "t1", "prompt": "fix it", "rollouts": [{"session": "s1", "reward": 1.0, "tokens": 9}]}]
    )
    session = {
        "session_id": "s1",
        "status": "COMPLETED",
        "metadata": {"harbor_task": {"name": "x"}},
        "trajectory": {
            "metadata": {"evaluation": {"reward": 1.0}},
            "traces": [
                {
                    "prompt_ids": [1, 2],
                    "response_ids": [3],
                    "loss_mask": [1],
                    "prompt_messages": [{"role": "user", "content": "fix it"}],
                    "response_messages": [],
                    "tools": [],
                    "reward": 1.0,
                }
            ],
        },
    }
    (rollouts / "task_t1").mkdir(parents=True)
    (rollouts / "task_t1" / "ses_s1.json").write_text(json.dumps(session))

    run = _run(tmp_path)
    assert run.sample_steps() == [3]
    assert run.samples(3)[0]["rollouts"][0]["session"] == "s1"
    trajectory = run.trajectory("t1", "s1")
    assert trajectory["metadata"] == {"harbor_task": {"name": "x"}, "evaluation": {"reward": 1.0}}
    assert set(trajectory["traces"][0]) == {
        "prompt_messages",
        "response_messages",
        "tools",
        "finish_reason",
        "reward",
    }
    with pytest.raises(ValueError):
        run.trajectory("../t1", "s1")


def test_server_serves_api_and_ui(tmp_path):
    mock.write(tmp_path / "demo", steps=12, groups=2, samples=3)
    base = board.serve([tmp_path], port=0, host="127.0.0.1")
    get = lambda path: _get(base, path)

    [status] = get("/api/runs")["runs"]
    assert (status["label"], status["step"], status["versions"]["samples"]) == ("demo", 12, 12)
    run = f"run={quote(status['key'])}"
    assert "rollout/reward_mean" in get(f"/api/tags?{run}")
    assert get(f"/api/metrics?{run}&tags=context_length")["context_length"]["steps"] == list(range(1, 13))
    assert set(get(f"/api/hardware?{run}")["roles"]) == {"train", "rollout"}
    groups = get(f"/api/samples?{run}&step=12")
    avg_turns = get(f"/api/metrics?{run}&tags=avg_turns")["avg_turns"]
    trajectories = [
        get(f"/api/trajectory?{run}&task={group['task']}&session={rollout['session']}")
        for group in groups
        for rollout in group["rollouts"]
    ]
    assert trajectories[0]["session_id"] == groups[0]["rollouts"][0]["session"]
    turns = sum(
        message["role"] == "assistant"
        for trajectory in trajectories
        for trace in trajectory["traces"]
        for message in trace["response_messages"]
    )
    assert avg_turns["steps"] == list(range(1, 13))
    assert avg_turns["values"][-1] == turns / len(trajectories)
    assert get(f"/api/config?{run}")["rollouts"] == "rollouts"
    with urllib.request.urlopen(base + "/") as response:
        assert b"app.js" in response.read()
    with pytest.raises(urllib.error.HTTPError, match="404"):
        get(f"/api/samples?{run}&step=99")
    with pytest.raises(urllib.error.HTTPError, match="404"):
        get("/api/tags?run=/etc")  # only scanned runs can be named


def test_an_error_keeps_request_text_out_of_the_status_line(tmp_path):
    mock.write(tmp_path / "实验1", steps=2, groups=1, samples=1)
    base = board.serve([tmp_path], port=0, host="127.0.0.1")
    run = f"run={quote(_get(base, '/api/runs')['runs'][0]['key'])}"
    # The pattern app.js reads an error's text with.
    shown = re.search(r"r\.text\(\)\)\.match\(/(.+?)/\)", (server.STATIC / "app.js").read_text()).group(1)

    with pytest.raises(urllib.error.HTTPError) as error:  # the text of a missing file names the run folder
        _get(base, f"/api/samples?{run}&step=7")
    assert error.value.reason == "Not Found"
    assert re.search(shown, error.value.read().decode()).group(1).endswith("/实验1/samples/7.json'")

    task = quote("a\r\nX-Injected: yes\r\n\r\n<script>")
    with pytest.raises(urllib.error.HTTPError) as error:
        _get(base, f"/api/trajectory?{run}&task={task}&session=s")
    assert error.value.reason == "Not Found" and "X-Injected" not in error.value.headers
    assert b"&lt;script&gt;/s" in error.value.read()  # the text is in the body, escaped


def _delete(base, runs, content_type="application/json"):
    body = json.dumps({"runs": [str(run) for run in runs]}).encode()
    request = urllib.request.Request(base + "/api/delete", body, {"Content-Type": content_type})
    with urllib.request.urlopen(request) as response:
        return json.loads(response.read())


def test_delete_removes_the_named_run_folders_and_no_live_one(tmp_path):
    names = ("done", "done/archived", "other", "running", "holds", "holds/running")
    runs = {name: mock.write(tmp_path / name, steps=2, groups=1, samples=1) for name in names}
    for name in ("done", "done/archived", "other", "holds"):  # the rest were written just now: live
        for file in ("run.json", "metrics.jsonl", "hardware.jsonl"):
            os.utime(runs[name] / file, (0, 0))
    base = board.serve([tmp_path], port=0, host="127.0.0.1")
    keys = lambda: [Path(run["key"]) for run in _get(base, "/api/runs")["runs"]]
    listed = lambda: sorted(key.relative_to(tmp_path).as_posix() for key in keys())
    assert listed() == sorted(names)

    for refused in ([tmp_path], ["/etc"], [runs["other"] / "samples"]):  # no run under the served folder
        with pytest.raises(urllib.error.HTTPError, match="404"):
            _delete(base, [runs["other"], *refused])
    with pytest.raises(urllib.error.HTTPError, match="404"):  # what a form on another site would send
        _delete(base, [runs["other"]], content_type="text/plain")
    assert listed() == sorted(names)

    named = [runs[name] for name in ("done/archived", "done", "running", "holds")]
    assert _delete(base, named) == {
        str(runs["done"]): None,
        str(runs["done/archived"]): None,
        str(runs["running"]): "still running",
        str(runs["holds"]): "still running",
    }
    assert listed() == ["holds", "holds/running", "other", "running"]
    assert not runs["done"].exists() and (runs["holds/running"] / "run.json").exists()


def test_a_run_json_of_another_tool_is_left_out_of_the_list(tmp_path):
    mock.write(tmp_path / "demo", steps=2, groups=1, samples=1)
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "run.json").write_text('{"name": "not a MineBrew run"}')
    base = board.serve([tmp_path], port=0, host="127.0.0.1")

    assert [status["label"] for status in _get(base, "/api/runs")["runs"]] == ["demo"]


def test_find_runs_two_levels_down(tmp_path):
    root = tmp_path.resolve()
    for name in ("a/run", "b", "c/d/e/too_deep"):
        board.init(root / name, kind="rl", config={})
    assert server.find_runs([root]) == {str(root / "a/run"): "a/run", str(root / "b"): "b"}
    assert server.find_runs([root / "b"]) == {str(root / "b"): "b"}
    board.init(root / "b" / "prev_r1", kind="rl", config={})  # a run archived inside the live run's directory
    board.init(root / "b" / "rollouts" / "task_1", kind="rl", config={})  # a served run is searched one level down
    assert list(server.find_runs([root / "b"]).values()) == ["b", "prev_r1"]
    assert server.find_runs([root, root / "b"]) == server.find_runs([root])  # the first served path names a run


def test_scan_follows_the_folder(tmp_path):
    a, b = (str(tmp_path.resolve() / name) for name in "ab")
    board.init(a, kind="rl", config={})
    board.log(a, 1, {"loss": 1.0})
    srv = server._Server(("127.0.0.1", 0), [tmp_path])
    srv.scan()
    run = srv.runs[a]
    run.refresh()
    board.init(b, kind="rl", config={})
    srv.scan()
    assert list(srv.runs) == [a, b] and srv.runs[a] is run  # a new run shows up, a known one keeps its offsets
    Path(b, "run.json").unlink()
    srv.scan()
    assert list(srv.runs) == [a] and run._offsets["metrics.jsonl"] > 0
    srv.server_close()


def test_a_run_made_again_at_the_same_path_starts_clean(tmp_path):
    path = tmp_path / "exp"
    board.init(path, kind="rl", config={})
    for step in (1, 2, 3):
        board.log(path, step, {"loss": 100.0 + step})
    board.log_hardware(path, [{"node": "n0", "index": 0, "role": "train", "util": 1.0, "mem": 1.0, "total": 80.0}])
    run = _run(tmp_path)
    shutil.rmtree(path)
    board.init(path, kind="rl", config={})
    board.log(path, 1, {"reward": 1.0})
    run.refresh()
    assert (sorted(run.series), run.status()["step"], run.polls, run.gpus) == (["reward"], 1, [], [])


def test_runs_are_rescanned_with_stable_keys(tmp_path):
    root = tmp_path.resolve()
    board.init(root / "a", kind="rl", config={})
    first = board.serve([tmp_path], port=0, host="127.0.0.1")
    keys = lambda base: [status["key"] for status in _get(base, "/api/runs")["runs"]]
    (root / "c").mkdir()
    (root / "c" / "run.json").write_text("")  # board.init caught halfway through its write
    assert keys(first) == [str(root / "a")]
    board.init(root / "b", kind="rl", config={})
    second = board.serve([tmp_path], port=0, host="127.0.0.1")
    assert keys(first) == keys(first) == keys(second) == [str(root / "a"), str(root / "b")]


def test_dropped_connections_stay_quiet(capsys):
    srv = server._Server(("127.0.0.1", 0), [])
    for error in (ConnectionResetError, BrokenPipeError, RuntimeError):
        try:
            raise error
        except error:
            srv.handle_error(None, ("127.0.0.1", 0))
    srv.server_close()
    err = capsys.readouterr().err
    assert "RuntimeError" in err and "ConnectionResetError" not in err and "BrokenPipeError" not in err


def test_label_text_has_wcag_aa_contrast_in_both_themes():
    def luminance(color):
        channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    def contrast(text, surface):
        low, high = sorted((luminance(text), luminance(surface)))
        return (high + 0.05) / (low + 0.05)

    css = (server.STATIC / "style.css").read_text()
    focused = re.search(r"\.run\.focus \.run-meta \{ color: var\((--[\w-]+)\)", css)  # this label sits on --surface-3
    pairs = [("--ink-3", "--bg"), ("--ink-3", "--surface"), ("--ink-3", "--surface-2")]
    pairs.append((focused.group(1) if focused else "--ink-3", "--surface-3"))
    for theme in css.split("}")[:2]:  # the light and the dark :root block
        color = dict(re.findall(r"(--[\w-]+): (#\w{6});", theme))
        assert [pair for pair in pairs if contrast(color[pair[0]], color[pair[1]]) < 4.5] == []
