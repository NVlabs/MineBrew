# AGENTS Guidelines for This Repository

## Goal of repo - Stage One (Completed)

This repo aims to refactor Molt (RL infra on NeMo Automodel Pytorch-native backend)
so all rollout related feature organically integrates with Polar (Harness native rollout
server that uses Slime as a reference trainer layer). 
The integration is double-sided. Molt uses only Polar as agent rollout backend and 
Polar uses Molt as the only training backend. All glue code and irrelevant code
(eg. Molt's own agent examples and Polar's dashboard and Slime & SGLang integrations) should be removed.
The only inference backend is vLLM engines controlled by Molt's Ray. 
Duplicating arguments and flags from either frameworks should merge into 
one and get configured in one place.

MineBrew is an independent project taking Molt and Polar as references only.
It should pin its own Nemo Automodel upstream and ship independent docker image.


## Meta Working Rules

Use these 5 private folders maintain the continuous lifecycle of this repo.
- `_proposal/` contain the proposed documents. Each file should be named after `{index}_{work tag}.md`, for example `1_code_migration.md`.
- `_summary/` contains working summaries of an agent work, for example `1_fix_login_ui.md`. Write a report not only when addressing a `_proposal` item, but also after completing some major refactors or change from the user, worth documenting for future reference.
- `_reference/` contains projects, papers and artifacts that the user uploads for the project. It's ready-only for your reference when the user brings about. Never edit or import package from that folder.
- `_asset/` contains reusable scripts and files for this project. You may edit and should upkeep it cleanly.
- `_tmp/` contains temporary files and files use make during work. Keep your ephemeral stuff for single working sessions and clean up after work done.

`metaskill` documents high-priority rules, styles and tastes that any projects should follow. It's read-only and you should not modify any of it. 
If `metaskill` is not yet installed in your skill registry, install it.
You should always load and read `metaskill` before work that requires any edit to the project (including writing a new proposal). 