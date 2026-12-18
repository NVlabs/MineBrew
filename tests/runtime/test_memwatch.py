"""The watchdog's readings of /proc, and what it ends for them. Its loop is not run here: it ends processes of other
mount namespaces."""

from __future__ import annotations

import os
import subprocess
from argparse import Namespace

import pytest

from minebrew.runtime import memwatch

GB = memwatch.GB
LIMITS = Namespace(task_cap_gb=128, task_threads=8192, task_processes=2000, node_threads=32000)
CAP, LOW = "OVER THE CAP", "LOW MEMORY"


def test_the_largest_processes_come_first_with_their_resident_size() -> None:
    sizes = memwatch.largest(5)

    assert sizes == sorted(sizes, reverse=True) and 1 <= len(sizes) <= 5
    assert all(size >= 0 and pid > 0 for size, pid in sizes)


def test_this_process_counts_among_the_nodes_threads_and_not_as_a_sandbox() -> None:
    own = memwatch.namespace("self")

    total, sandboxes = memwatch.threads(own)

    assert own and total >= 1
    assert all(os.getpid() not in pids for _, pids in sandboxes)
    assert sandboxes == sorted(sandboxes, reverse=True)


def test_processes_of_another_mount_namespace_are_grouped_into_a_sandbox() -> None:
    own = memwatch.namespace("self")
    child = subprocess.Popen(["sleep", "30"])
    try:
        total, sandboxes = memwatch.threads("mnt:[not this one]")
    finally:
        child.kill()
        child.wait()

    [(count, pids)] = [(count, pids) for count, pids in sandboxes if os.getpid() in pids]
    assert child.pid in pids and len(pids) <= count <= total
    assert {memwatch.namespace(pid) for pid in pids} <= {own, ""}  # "" for one that ended meanwhile


def test_memory_is_read_in_bytes() -> None:
    memory = memwatch.meminfo()

    assert 0 < memory["MemAvailable"] <= memory["MemTotal"]
    assert memory["MemTotal"] > memwatch.GB // 4


def test_process_log_omits_paths_and_arguments() -> None:
    child = subprocess.Popen(["/bin/sh", "-c", "read line", "private-argument"], stdin=subprocess.PIPE)
    try:
        assert memwatch.command(child.pid) == "sh"
    finally:
        child.communicate()


def test_a_process_that_is_gone_has_no_namespace_and_a_placeholder_command() -> None:
    assert memwatch.namespace(2**22 + 1) == ""
    assert memwatch.command(2**22 + 1) == "?"
    assert "pytest" in memwatch.command(os.getpid()) or "python" in memwatch.command(os.getpid())


@pytest.mark.parametrize(("node_gb", "floor_gb"), [(64, 16), (128, 32), (256, 64), (1280, 64), (2000, 100)])
def test_the_default_floor_is_a_twentieth_of_the_node_between_64_gb_and_a_quarter_of_it(node_gb, floor_gb) -> None:
    assert memwatch.default_floor(node_gb * GB) == floor_gb * GB


@pytest.mark.parametrize(
    ("top", "low", "ended"),
    [
        # Above the cap: each such task process, and never one of the launcher's own.
        ([(200, 1, False), (130, 2, True), (129, 3, True), (128, 4, True)], False, [(130, 2, CAP), (129, 3, CAP)]),
        ([(200, 1, False), (130, 2, True), (40, 3, True)], True, [(130, 2, CAP)]),
        # Low memory: the largest task process alone, if ending it frees anything.
        ([(200, 1, False), (40, 2, True), (9, 3, True)], True, [(40, 2, LOW)]),
        ([(200, 1, False), (40, 2, True)], False, []),
        ([(8, 2, True)], True, [(8, 2, LOW)]),
        ([(200, 1, False), (7, 2, True)], True, []),
    ],
)
def test_task_processes_end_above_the_cap_or_the_largest_one_when_memory_is_low(top, low, ended) -> None:
    top = [(size * GB, pid, task) for size, pid, task in top]

    _, heavy = memwatch.condemned(top, [], 0, low, LIMITS)

    assert heavy == [(size * GB, pid, why) for size, pid, why in ended]


@pytest.mark.parametrize(
    ("sandboxes", "node_threads", "ended"),
    [
        # Over a limit of its own: threads, or processes.
        ([(9000, [1, 2]), (2500, list(range(10, 2011))), (300, [5])], 12000, [0, 1]),
        ([(8192, [1])], 0, []),
        ([(2500, list(range(2000)))], 0, []),
        # The node over its limit: the sandbox with the most threads, unless it is too small to be the cause.
        ([(3000, [1, 2]), (2000, [3])], 32001, [0]),
        ([(1024, [1])], 32001, [0]),
        ([(1000, [1, 2]), (900, [3])], 32001, []),
        ([(3000, [1, 2]), (2000, [3])], 32000, []),
        ([], 40000, []),
        # Both at once: only the sandbox over its own limit goes this round.
        ([(3000, [1]), (2500, list(range(10, 2011)))], 32001, [1]),
    ],
)
def test_a_sandbox_ends_over_its_own_limits_or_as_the_largest_when_the_node_is(sandboxes, node_threads, ended) -> None:
    crowded, _ = memwatch.condemned([], sandboxes, node_threads, False, LIMITS)

    assert crowded == [sandboxes[index] for index in ended]
