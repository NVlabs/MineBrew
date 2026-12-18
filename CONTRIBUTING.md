# Contributing to MineBrew

Bug reports, fixes, new harness presets, recipes and docs are all welcome. For anything larger than a fix, open an issue first so we can agree on the shape before you write it.

Report security problems privately, as [SECURITY.md](SECURITY.md) describes, not in an issue.

## Set up

[Install MineBrew](docs/quickstart.md#install) with Docker. The image runs the copy of `minebrew` that was installed when it was built, so point it at your checkout:

```bash
docker exec -it -e PYTHONPATH="$PWD" -w "$PWD" minebrew bash
```

In that shell, `mbrew` and `python -m minebrew` both run your checkout.

## Run the tests

The published image does not ship the test packages. Install them once per container:

```bash
pip install pytest pytest-asyncio
```

```bash
python -m pytest tests -q
```

The suite needs no GPU and takes under a minute.

## What a change needs

| If you | Then |
|---|---|
| Add a file under `minebrew/` | Start it with the two SPDX lines the other files have. A test checks for them |
| Add or change a config key | Give it a docstring, then regenerate the tables in `docs/config.md` with `mbrew help --markdown` |
| Change a command, a flag or a file path | Update the pages that name it. `tests/test_docs.py` checks every command, flag, config key and link in `README.md`, `docs/`, `skills/` and `examples/` |
| Add a dependency | Add it to `requirements.txt` and to [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) with its license |
| Bring in code from another project | Keep its copyright notice in the file header, say where it came from, and add it to [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) |

Lines are at most 119 characters; `pyproject.toml` holds the ruff settings.

## Pull requests

- Branch from `main`. Keep one topic per pull request.
- Add or update tests for what you changed, and say in the description what you ran.
- Sign off every commit (below).

## Signing Your Work

* We require that all contributors "sign-off" on their commits. This certifies that the contribution is your original work, or you have rights to submit it under the same license, or a compatible license.

  * Any contribution which contains commits that are not Signed-Off will not be accepted.

* To sign off on a commit you simply use the `--signoff` (or `-s`) option when committing your changes:
  ```bash
  $ git commit -s -m "Add cool feature."
  ```
  This will append the following to your commit message:
  ```
  Signed-off-by: Your Name <your@email.com>
  ```

* Full text of the DCO:

  ```
  Developer Certificate of Origin
  Version 1.1

  Copyright (C) 2004, 2006 The Linux Foundation and its contributors.

  Everyone is permitted to copy and distribute verbatim copies of this
  license document, but changing it is not allowed.


  Developer's Certificate of Origin 1.1

  By making a contribution to this project, I certify that:

  (a) The contribution was created in whole or in part by me and I
      have the right to submit it under the open source license
      indicated in the file; or

  (b) The contribution is based upon previous work that, to the best
      of my knowledge, is covered under an appropriate open source
      license and I have the right under that license to submit that
      work with modifications, whether created in whole or in part
      by me, under the same open source license (unless I am
      permitted to submit under a different license), as indicated
      in the file; or

  (c) The contribution was provided directly to me by some other
      person who certified (a), (b) or (c) and I have not modified
      it.

  (d) I understand and agree that this project and the contribution
      are public and that a record of the contribution (including all
      personal information I submit with it, including my sign-off) is
      maintained indefinitely and may be redistributed consistent with
      this project or the open source license(s) involved.
  ```
