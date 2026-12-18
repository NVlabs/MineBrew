# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""HTTP server for board run directories: the static UI plus a small JSON API.

It reads the run folders, with one exception: ``POST /api/delete`` removes the ones the page names.
"""

import json
import re
import shutil
import socket
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

STATIC = Path(__file__).with_name("static")
_ID = re.compile(r"[\w.-]+")
_MAX_POLLS = 1500  # hardware points returned per run; longer histories are averaged into buckets
LIVE_S = 180  # a run is live while one of its files changed this recently; app.js has the same number


class Run:
    """One run directory, parsed incrementally as the trainer appends to it."""

    def __init__(self, path: Path, label: str):
        self.path = path
        self.label = label
        self._start = None  # start time of the run the records below were read from
        self.series = {}  # tag -> {step: (time, value)}
        self.polls = []  # (time, {role: [util sum, mem sum, gpu count]})
        self.gpus = []  # latest poll
        self._offsets = {}

    def info(self) -> dict:
        # parse_constant keeps an inf/nan config value as text so the response stays valid JSON
        return json.loads((self.path / "run.json").read_text(), parse_constant=str)

    def refresh(self) -> None:
        start = self.info()["start"]
        if start != self._start:  # another run: the folder was deleted and made again at the same path
            self._start, self.series, self.polls, self.gpus, self._offsets = start, {}, [], [], {}
        for record in self._new_records("metrics.jsonl"):
            step, at = record.pop("step"), record.pop("time")
            for tag, value in record.items():
                self.series.setdefault(tag, {})[step] = (at, value)
        for record in self._new_records("hardware.jsonl"):
            roles = {}
            for gpu in record["gpus"]:
                sums = roles.setdefault(gpu["role"], [0.0, 0.0, 0])
                sums[0] += gpu["util"]
                sums[1] += gpu["mem"]
                sums[2] += 1
            self.polls.append((record["time"], roles))
            self.gpus = record["gpus"]

    def _new_records(self, name: str) -> list:
        """Records appended to ``name`` since the last read. A partial last line waits for its newline."""
        offset = self._offsets.get(name, 0)
        try:
            with open(self.path / name, "rb") as file:
                file.seek(offset)
                data = file.read()
        except FileNotFoundError:
            return []
        end = data.rfind(b"\n") + 1
        self._offsets[name] = offset + end
        records = []
        for line in data[:end].splitlines():
            try:
                records.append(json.loads(line))
            except ValueError:
                pass  # blank, or cut short by a kill or a full disk: the lines around it still count
        return records

    def status(self) -> dict:
        info = self.info()
        sample_steps = self.sample_steps()
        files = [self.path / name for name in ("run.json", "metrics.jsonl", "hardware.jsonl")]
        return {
            "key": str(self.path),
            "label": self.label,
            "kind": info["kind"],
            "start": info["start"],
            "step": max((max(points) for points in self.series.values() if points), default=None),
            "updated": max(path.stat().st_mtime for path in files if path.exists()),
            "versions": {
                "metrics": self._offsets.get("metrics.jsonl", 0),
                "hardware": self._offsets.get("hardware.jsonl", 0),
                "samples": sample_steps[-1] if sample_steps else None,
            },
        }

    def metrics(self, tags: list) -> dict:
        out = {}
        for tag in tags:
            points = self.series.get(tag, {})
            steps = sorted(points)
            out[tag] = {
                "steps": steps,
                "times": [points[step][0] for step in steps],
                "values": [points[step][1] for step in steps],
            }
        return out

    def hardware(self) -> dict:
        """Mean utilization and memory per GPU role over time, plus every GPU in the latest poll."""
        roles = sorted({role for _, poll in self.polls for role in poll})
        size = max(1, -(-len(self.polls) // _MAX_POLLS))
        times, series = [], {role: {"util": [], "mem": []} for role in roles}
        for start in range(0, len(self.polls), size):
            bucket = self.polls[start : start + size]
            times.append(bucket[-1][0])
            for role in roles:
                sums = [poll[role] for _, poll in bucket if role in poll]
                count = sum(s[2] for s in sums)
                series[role]["util"].append(sum(s[0] for s in sums) / count if count else None)
                series[role]["mem"].append(sum(s[1] for s in sums) / count if count else None)
        return {"times": times, "roles": series, "gpus": self.gpus}

    def sample_steps(self) -> list:
        return sorted(int(path.stem) for path in (self.path / "samples").glob("*.json") if path.stem.isdigit())

    def samples(self, step: int) -> list:
        return json.loads((self.path / "samples" / f"{step}.json").read_text())

    def trajectory(self, task: str, session: str) -> dict:
        """A session result without its token arrays, which the UI never shows."""
        if not (_ID.fullmatch(task) and _ID.fullmatch(session)):
            raise ValueError(f"bad session id {task}/{session}")
        rollouts = self.info()["rollouts"]
        if not rollouts:
            raise FileNotFoundError("the run records no rollouts directory")
        result = json.loads((self.path / rollouts / f"task_{task}" / f"ses_{session}.json").read_text())
        trajectory = result.pop("trajectory", None) or {}
        metadata = trajectory.get("metadata") or {}
        keep = ("prompt_messages", "response_messages", "tools", "finish_reason", "reward")
        result["metadata"] = {**(result.get("metadata") or {}), **metadata}
        result["traces"] = [{key: trace.get(key) for key in keep} for trace in trajectory.get("traces", [])]
        return result


def find_runs(paths) -> dict:
    """{absolute run path: label} for the runs up to two levels below each path.

    A path that is itself a run gives that run and the runs one level below it, where archived runs sit. Its
    second level is the rollouts/task_* folders, which hold no run. A label is the run's path relative to the
    served path it was found under, or its own name when the served path is the run itself. A run found under
    several served paths keeps its first label.
    """
    found = {}
    for base in (Path(path).resolve() for path in paths):
        levels = ("run.json", "*/run.json") if (base / "run.json").exists() else ("*/run.json", "*/*/run.json")
        for hit in (hit for level in levels for hit in sorted(base.glob(level))):
            run = hit.parent
            found.setdefault(str(run), run.relative_to(base).as_posix() if run != base else base.name)
    return found


def _status(run: Run) -> dict | None:
    try:
        run.refresh()
        return run.status()
    except (OSError, ValueError, KeyError):
        # run.json is mid-write or was deleted since the scan (the next poll sees it settled), or is another tool's.
        return None


class _Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC), **kwargs)

    def log_message(self, *args):
        pass  # the board shares stdout with training

    def do_GET(self):
        url = urlparse(self.path)
        if not url.path.startswith("/api/"):
            return super().do_GET()
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        try:
            with self.server.lock:
                payload = self._api(url.path.removeprefix("/api/"), query)
        except (FileNotFoundError, KeyError, ValueError) as error:
            # The text can come from the request. send_error escapes it in the body; the status line stays fixed.
            return self.send_error(404, explain=str(error))
        self._send(payload)

    def do_POST(self):
        """``/api/delete`` with ``{"runs": [key, ...]}`` removes those run folders: {key: null, or why it stays}."""
        # The page sends JSON. A form on another site cannot: a browser asks first, and gets no answer here.
        if urlparse(self.path).path != "/api/delete" or self.headers.get("Content-Type") != "application/json":
            return self.send_error(404)
        try:
            keys = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))["runs"]
            self._send(self.server.delete(keys))
        except (KeyError, TypeError, ValueError) as error:
            self.send_error(404, explain=str(error))

    def _send(self, payload) -> None:
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _api(self, route: str, query: dict):
        if route == "runs":
            self.server.scan()
            statuses = map(_status, self.server.runs.values())
            return {"now": time.time(), "runs": [status for status in statuses if status]}
        run = self.server.runs[query["run"]]
        run.refresh()
        if route == "config":
            return run.info()
        if route == "tags":
            return sorted(run.series)
        if route == "metrics":
            return run.metrics(query["tags"].split(","))
        if route == "hardware":
            return run.hardware()
        if route == "samples":
            return run.samples(int(query["step"])) if "step" in query else run.sample_steps()
        if route == "trajectory":
            return run.trajectory(query["task"], query["session"])
        raise KeyError(route)


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, paths):
        super().__init__(address, _Handler)
        self.paths = list(paths)
        self.lock = threading.Lock()
        self.runs = {}  # key -> Run, kept across scans so each run's file offsets survive

    def scan(self) -> None:
        """Pick up new runs, keep known ones and drop those whose run.json is gone."""
        self.runs = {key: self.runs.get(key) or Run(Path(key), label) for key, label in find_runs(self.paths).items()}

    def delete(self, keys: list) -> dict:
        """Remove the run folders of ``keys`` from disk, with all they hold: {key: None, or why it stays}.

        Only a run found under the served folders can be named. One that is still written to stays, and so does
        one with such a run inside it.
        """
        with self.lock:
            self.scan()
            named = [self.runs[key].path for key in keys]
            recent = time.time() - LIVE_S
            live = [run.path for run in self.runs.values() if (_status(run) or {"updated": 0})["updated"] > recent]
        outcome = {}
        for path in sorted(named):  # a run before the runs inside it, which are gone with it
            try:
                if any(path in (run, *run.parents) for run in live):
                    outcome[str(path)] = "still running"
                    continue
                if path.exists():
                    shutil.rmtree(path)
                outcome[str(path)] = None
            except OSError as error:
                outcome[str(path)] = str(error)
        return outcome

    def handle_error(self, request, client_address):
        # Browsers open spare connections and drop them unused; that is not worth a traceback in the training log.
        if not isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError)):
            super().handle_error(request, client_address)


def serve(paths, port: int = 6006, host: str = "0.0.0.0") -> str:
    """Serve the board for the runs under ``paths`` from a daemon thread and return its URL.

    The paths are rescanned on every poll of the run list, so a run started later shows up. A taken port falls back
    to a free one: the board must never stop a training launch.
    """
    try:
        server = _Server((host, port), paths)
    except OSError:
        server = _Server((host, 0), paths)
    server.scan()
    threading.Thread(target=server.serve_forever, name="board", daemon=True).start()
    # A wildcard bind is reachable on the outbound interface's address; connecting a UDP socket sends nothing.
    address = host
    if host == "0.0.0.0":
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            try:
                probe.connect(("10.255.255.255", 1))
                address = probe.getsockname()[0]
            except OSError:
                address = socket.gethostname()
    return f"http://{address}:{server.server_address[1]}"
