# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""``mbrew board PATH [PATH ...]``: serve run directories, or the runs found under them, for comparison.

The paths are rescanned while the board is open, so runs started later appear and deleted ones drop off.
"""

import argparse
import threading

from minebrew.board import serve


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="mbrew board", description=__doc__)
    parser.add_argument("paths", nargs="+", help="run directories, or directories holding runs, up to two levels down")
    parser.add_argument("--port", type=int, default=6006)
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args(argv)
    print(f"[board] {serve(args.paths, port=args.port, host=args.host)}", flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    main()
