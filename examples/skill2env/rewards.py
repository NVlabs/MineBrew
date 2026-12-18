"""The rewards of the Skill2Env recipes, as project plugins.

A data file selects one by path, relative to where ``mbrew`` runs:

  [evaluator]
  strategy = "examples/skill2env/rewards.py:Square"

Both subclass the built-in Harbor evaluator, which runs the task's ``tests/test.sh`` and reads the reward it
writes. They keep that raw score as ``outcome_reward``, the number the board plots, and change only what the
traces train on. Copy this file into your own project to shape a reward the same way.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from minebrew.trajectory import EvalContext, EvalResult, Trajectory
from minebrew.trajectory.evaluator.harbor import HarborEvaluator


class Square(HarborEvaluator):
    """Train on the squared Harbor reward, so a partial pass earns far less than a full one.

    Whether the session loaded the skills its task names in ``[metadata] required_skills`` is recorded as the
    metric ``skill_used`` and earns nothing.
    """

    async def evaluate(self, trajectory: Trajectory, context: EvalContext) -> EvalResult:
        result = await super().evaluate(trajectory, context)
        result.trace_rewards = [result.outcome_reward**2] * len(trajectory.traces)
        result.metadata["metrics"] = {"skill_used": float(_skill_used(trajectory, context))}
        return result


class SquareEncourageSkill(HarborEvaluator):
    """Train on the squared Harbor reward, with a small share kept for passes that loaded the task's skill.

    The reward is ``0.9 * score**2 + 0.1 * bonus``. The bonus is 1 when the raw score is 0.8 or more and the session
    loaded every skill the task names in ``[metadata] required_skills`` of its ``task.toml``, else 0. A session
    that scores 0.95 or more with the skill earns more than a full pass without it (0.9).

    A skill counts as loaded when a tool call has ``skills/<skill>/`` in its arguments, or when a skill tool was
    called with the skill's name: that of its folder, or the ``name`` its ``SKILL.md`` gives it, which is the one
    agents list it under. Loading other skills as well takes nothing away.
    """

    BONUS = 0.1  # the share of the reward the bonus holds; the squared score holds the rest
    BONUS_SCORE = 0.8  # the raw score a session needs for the bonus

    async def evaluate(self, trajectory: Trajectory, context: EvalContext) -> EvalResult:
        result = await super().evaluate(trajectory, context)
        skill_used = _skill_used(trajectory, context)
        skill_bonus = skill_used and result.outcome_reward >= self.BONUS_SCORE
        reward = (1 - self.BONUS) * result.outcome_reward**2 + self.BONUS * skill_bonus
        result.trace_rewards = [reward] * len(trajectory.traces)
        result.metadata["metrics"] = {"skill_used": float(skill_used), "skill_bonus": float(skill_bonus)}
        return result


def _skill_used(trajectory: Trajectory, context: EvalContext) -> bool:
    """Whether the session loaded every skill its task names in ``[metadata] required_skills``."""
    required = context.task.metadata.get("harbor_metadata", {}).get("required_skills", [])
    calls = list(_tool_calls(trajectory))
    skills = context.task.runtime.skills  # the task's skills folder on the host
    return bool(required) and all(_loaded(skill, _listed_name(skills, skill), calls) for skill in required)


def _tool_calls(trajectory: Trajectory) -> Iterator[tuple[str, list[str]]]:
    """Every tool call of a session: the tool's name and the strings among its arguments."""
    for trace in trajectory.traces:
        for message in [*trace.prompt_messages, *trace.response_messages]:
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                arguments = function.get("arguments")
                if isinstance(arguments, str):
                    try:
                        arguments = json.loads(arguments)
                    except ValueError:
                        pass  # arguments the model left malformed are searched as the text they are
                yield str(function.get("name") or ""), list(_strings(arguments))


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _listed_name(skills: str | None, skill: str) -> str:
    """The ``name`` in the front matter of a skill's ``SKILL.md``; the folder's name when it gives none."""
    try:
        front_matter = Path(skills or "", skill, "SKILL.md").read_text(errors="replace").split("\n---", 1)[0]
    except OSError:
        return skill
    name = re.search(r"^name:[ \t]*(.+?)[ \t]*$", front_matter, re.MULTILINE)
    return name.group(1).strip("\"'") if name else skill


def _loaded(skill: str, listed_name: str, calls: list[tuple[str, list[str]]]) -> bool:
    """Whether a tool call read from the skill's folder, or a skill tool was called with one of its names."""
    for tool, arguments in calls:
        if any(f"skills/{skill}/" in argument for argument in arguments):
            return True
        # A skill tool may take the bare name or one qualified by a folder, such as ``category/name``.
        named = {argument.strip().rsplit("/", 1)[-1] for argument in arguments}
        if "skill" in tool.lower() and named & {skill, listed_name}:
            return True
    return False
