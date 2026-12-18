# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Monitor sandbox memory and thread counts on Slurm nodes without per-task cgroups.

    python -m minebrew.runtime.memwatch <log file> &

The launcher starts one watcher per node. It groups processes by mount namespace,
logs usage every minute and stops oversized processes or entire sandboxes under
pressure. See ``condemned`` for the selection rules.
"""

import argparse
import os
import signal
import time

GB = 1 << 30
PAGE = os.sysconf("SC_PAGE_SIZE")
SMALLEST_KILL = 8 * GB  # below this a kill frees nothing
SMALLEST_THREAD_KILL = 1024  # a sandbox below this is not what fills the node
POLL, REPORT = 10, 60


def meminfo() -> dict[str, int]:
    with open("/proc/meminfo") as file:
        return {line.split(":")[0]: int(line.split()[1]) * 1024 for line in file}


def namespace(pid: int | str) -> str:
    try:
        return os.readlink(f"/proc/{pid}/ns/mnt")
    except OSError:
        return ""  # gone, or not ours to look at


def largest(count: int) -> list[tuple[int, int]]:
    """(resident bytes, pid) of the `count` largest processes."""
    sizes = []
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                with open(f"/proc/{pid}/statm") as file:
                    sizes.append((int(file.read().split()[1]) * PAGE, int(pid)))
            except (OSError, IndexError, ValueError):
                pass  # the process ended while it was read
    return sorted(sizes, reverse=True)[:count]


def threads(own: str) -> tuple[int, list[tuple[int, list[int]]]]:
    """The node's threads, and (threads, pids) of every task sandbox, the one with the most first."""
    total, sandboxes = 0, {}
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                with open(f"/proc/{pid}/stat") as file:
                    count = int(file.read().rsplit(")", 1)[1].split()[17])  # num_threads, after the command name
            except (OSError, IndexError, ValueError):
                continue  # the process ended while it was read
            total += count
            space = namespace(pid)
            if space not in ("", own):
                held = sandboxes.setdefault(space, [0, []])
                held[0] += count
                held[1].append(int(pid))
    return total, sorted(((count, pids) for count, pids in sandboxes.values()), reverse=True)


def command(pid: int) -> str:
    """Log only the process name. Arguments can contain credentials and task data."""
    try:
        with open(f"/proc/{pid}/comm", errors="replace") as file:
            return file.readline().strip() or "?"
    except OSError:
        return "?"


def default_floor(total: int) -> int:
    """Available memory to act below on a node of ``total`` bytes: a twentieth, at least 64 GB, at most a quarter."""
    return min(max(64 * GB, total // 20), total // 4)


def condemned(
    top: list[tuple[int, int, bool]],
    sandboxes: list[tuple[int, list[int]]],
    node_threads: int,
    low: bool,
    limits: argparse.Namespace,
) -> tuple[list[tuple[int, list[int]]], list[tuple[int, int, str]]]:
    """What one round of readings ends: the sandboxes with too many threads, and the task processes too large.

    ``top`` is (resident bytes, pid, whether it is a task's) of the largest processes, ``sandboxes`` is what
    ``threads`` returns, and ``low`` says the node is below its floor. A sandbox goes when it is over a limit of its
    own. When none is and the node is over its thread limit, the one that holds the most goes. A task process
    goes when it is above the cap, or when memory is low and it is the largest. It comes as (resident bytes,
    pid, why), where ``why`` starts its line in the log.
    """
    crowded = [
        (count, pids) for count, pids in sandboxes if count > limits.task_threads or len(pids) > limits.task_processes
    ]
    if not crowded and node_threads > limits.node_threads and sandboxes and sandboxes[0][0] >= SMALLEST_THREAD_KILL:
        crowded = sandboxes[:1]
    tasks = [(size, pid) for size, pid, task in top if task]
    over = [(size, pid, "OVER THE CAP") for size, pid in tasks if size > limits.task_cap_gb * GB]
    return crowded, over or [(size, pid, "LOW MEMORY") for size, pid in tasks if low and size >= SMALLEST_KILL][:1]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m minebrew.runtime.memwatch", description=__doc__.split("\n")[0])
    parser.add_argument("log", help="file the lines are appended to")
    parser.add_argument(
        "--floor-gb", type=float, default=0,
        help="act below this much available memory (default: a twentieth of the node, at least 64 but no more than "
        "a quarter of it)",
    )
    parser.add_argument("--task-cap-gb", type=float, default=128, help="a task process above this is killed (default: 128)")
    parser.add_argument("--task-threads", type=int, default=8192, help="threads one sandbox may hold (default: 8192)")
    parser.add_argument("--task-processes", type=int, default=2000, help="processes one sandbox may hold (default: 2000)")
    parser.add_argument("--node-threads", type=int, default=32000, help="threads of the node before the largest sandbox goes (default: 32000)")
    args = parser.parse_args(argv)
    path = args.log
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    own = namespace("self")
    floor = args.floor_gb * GB or default_floor(meminfo()["MemTotal"])
    reported = 0.0
    with open(path, "a", buffering=1) as log:
        log.write(f"{time.strftime('%F %T')} watching, floor {floor / GB:.0f} GB\n")
        while True:
            memory = meminfo()
            low = memory["MemAvailable"] < floor
            top = [(size, pid, namespace(pid) not in ("", own)) for size, pid in largest(20)]
            node_threads, sandboxes = threads(own)
            crowded, heavy = condemned(top, sandboxes, node_threads, low, args)
            for count, pids in crowded:
                log.write(
                    f"{time.strftime('%F %T')} TOO MANY THREADS: the node has {node_threads}, killing the {len(pids)} "
                    f"processes of a task with {count} threads: {command(max(pids))}\n"
                )
                for pid in pids:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass  # it ended by itself
            if low or heavy or time.monotonic() - reported >= REPORT:
                reported = time.monotonic()
                shown = " | ".join(
                    f"{size / GB:.0f}G {'task ' if task else ''}{pid} {command(pid)}" for size, pid, task in top[:5]
                )
                log.write(
                    f"{time.strftime('%F %T')} available {memory['MemAvailable'] / GB:.0f} of "
                    f"{memory['MemTotal'] / GB:.0f} GB, tmpfs {memory.get('Shmem', 0) / GB:.0f}, threads {node_threads}"
                    f"{f', most {sandboxes[0][0]} in a task of {len(sandboxes[0][1])} processes' if sandboxes else ''}"
                    f" | {shown}\n"
                )
                for size, pid, why in heavy:
                    log.write(f"{time.strftime('%F %T')} {why}: killing task process {pid}, {size / GB:.0f} GB: {command(pid)}\n")
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError as error:
                        log.write(f"{time.strftime('%F %T')} kill failed: {error}\n")
                if low and not heavy:
                    log.write(f"{time.strftime('%F %T')} LOW MEMORY and no task process of {SMALLEST_KILL / GB:.0f} GB or more\n")
            time.sleep(POLL)


if __name__ == "__main__":
    main()
