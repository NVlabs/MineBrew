"""The reward of DR Tulu 2: an LLM judge reads the agent's last message.

A question with a reference ``answer`` scores 1 or 0. The judge first extracts the final answer from the message,
then compares only that with the reference. A question with ``rubrics`` scores the weight of the rubrics the message
meets, as a share of the positive weight, from 0 to 1. A session that ends without an answer scores 0.

The judge is any OpenAI-compatible server, at ``JUDGE_URL`` (``http://host:port/v1``) under the model name ``judge``.
The Slurm launcher starts one and sets the variable when ``slurm.env`` names a ``JUDGE_MODEL``.

The prompts and the scoring are those of DR Tulu 2 (https://github.com/allenai/dr-tulu2, Apache License 2.0), with
the rubric judgments returned as JSON instead of a function call.
"""

from __future__ import annotations

import asyncio
import json
import os
import re

import httpx

from minebrew.trajectory import BaseTrajectoryEvaluator, EvalContext, EvalResult, Trajectory

EXTRACT = """\
I will give you a [question], and a verbose candidate [response] to this [question]. You are to extract the final \
predicted answer from the [response] to this [question].

[question]: {question}

[response]: {response}

Carefully read the model's reasoning and identify the **final concluded exact answer**. Put 'None' if there is no \
concluded exact, final answer to extract from the response.

You should output in the following format:
<explanation>brief explanation for why this is the final concluded exact answer in the response</explanation>
<extracted_answer>the exact final answer extracted</extracted_answer>
"""
COMPARE = """\
Judge whether the following [response] to [question] is correct or not based on the precise and unambiguous \
[correct_answer] below.

[question]: {question}

[correct_answer]: {answer}

[response]: {response}

You should output in the following format:
<explanation>brief explanation for why the [response] is correct or incorrect based on [correct_answer], focusing \
only on if there are meaningful differences between [correct_answer] and the [response]. Do not comment on any \
background to the problem, do not attempt to solve the problem, do not argue for any answer different than \
[correct_answer], focus only on whether the answers match.</explanation>
<judgement>Answer 'yes' if [response] matches the [correct_answer] given above. Answer 'no' otherwise, i.e. if there \
is any inconsistency, ambiguity, non-equivalency, or if the response is incorrect.</judgement>
"""
GRADE = """\
You are an impartial evaluator. Judge the candidate output independently against every supplied rubric.

# TASK INPUT
<inputs>
{question}
</inputs>

# CANDIDATE OUTPUT
<output>
{response}
</output>

# RUBRICS
<rubrics>
{rubrics}
</rubrics>

# JUDGING RULES
1. Judge only the candidate output against the task input and that rubric's criterion.
2. Do not let success or failure on one rubric affect another.
3. Give one judgment for every rubric, under its rubric_id.
4. `feedback` must briefly justify the label using concrete evidence from the candidate output, or state what \
required content is missing.
"""
PENALTY = (
    "This is a penalty condition. Return pass ONLY if the described error or bad behavior is present in the response; "
    "return fail if it is absent. Pass here means the penalty applies, not that the response is good. Condition: "
)
ATTEMPTS = 8  # with the waits between them, about two minutes: a judge that is still loading is waited for


class Judge(BaseTrajectoryEvaluator):
    """``question`` with either ``answer`` or ``rubrics``, which the task reader sets for each task."""

    def __init__(self, *, question: str, answer: str | None = None, rubrics: list[dict] | None = None) -> None:
        if (answer is None) == (rubrics is None):
            raise ValueError("a task is graded by an answer or by rubrics: give one of the two")
        self.question, self.answer, self.rubrics = question, answer, rubrics

    async def evaluate(self, trajectory: Trajectory, context: EvalContext) -> EvalResult:
        response, score, notes = last_message(trajectory), 0.0, None
        if response:
            async with httpx.AsyncClient(base_url=os.environ["JUDGE_URL"], timeout=600) as judge:
                grade = self._match if self.rubrics is None else self._grade
                score, notes = await grade(judge, response)
        metrics = {
            "answered": bool(response),
            "context_edits": context_edits(trajectory),
            "traces": len(trajectory.traces),
            f"reward_{context.task.metadata['partition']}": score,
        }
        return EvalResult(outcome_reward=score, metadata={"judge": notes, "metrics": metrics})

    async def _match(self, judge: httpx.AsyncClient, response: str) -> tuple[float, dict]:
        prompt = EXTRACT.format(question=self.question, response=response)
        extracted = await ask(judge, prompt, r"<extracted_answer>(.*?)</extracted_answer>")
        if extracted.lower() in ("", "none"):
            return 0.0, {"extracted": extracted}
        prompt = COMPARE.format(question=self.question, answer=self.answer, response=extracted)
        verdict = await ask(judge, prompt, r"<judgement>[^<]*?\b(yes|no)\b")
        return float(verdict.lower() == "yes"), {"extracted": extracted, "verdict": verdict}

    async def _grade(self, judge: httpx.AsyncClient, response: str) -> tuple[float, dict]:
        weights = [rubric.get("weight", 1) for rubric in self.rubrics]
        listed = "\n\n".join(
            f"rubric_id: {index}\ncriterion: {PENALTY if weight < 0 else ''}{rubric['text']}"
            for index, (rubric, weight) in enumerate(zip(self.rubrics, weights))
        )
        prompt = GRADE.format(question=self.question, response=response, rubrics=listed)
        reply = await ask(judge, prompt, r"\A(.*)\Z", rubrics=len(weights))
        judgments = json.loads(reply, strict=False)  # a judge may write a line break as it is
        met = sum(weight for index, weight in enumerate(weights) if judgments[str(index)]["label"] == "pass")
        return max(0.0, met / sum(weight for weight in weights if weight > 0)), {"judgments": judgments}


def judgment_schema(count: int) -> dict:
    """The JSON the judge must write: one judgment for each of ``count`` rubrics."""

    def table(fields: dict) -> dict:
        return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}

    judgment = table({"feedback": {"type": "string", "maxLength": 400}, "label": {"enum": ["pass", "fail"]}})
    return table({str(index): judgment for index in range(count)})


async def ask(judge: httpx.AsyncClient, prompt: str, wanted: str, rubrics: int = 0) -> str:
    """What the pattern ``wanted`` finds in the judge's reply. An unusable reply or a judge out of reach is asked
    again; after the last attempt the error leaves the session's task group out of training."""
    body = {
        "model": "judge",
        "messages": [{"role": "user", "content": prompt}],
        # Room for every judgment and no more: a greedy reply sometimes never ends, and then only a new try helps.
        "max_tokens": 2048 + 128 * rubrics,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    if rubrics:
        schema = {"name": "judgments", "schema": judgment_schema(rubrics)}
        body["response_format"] = {"type": "json_schema", "json_schema": schema}
    for attempt in range(ATTEMPTS):
        try:
            # The first try is greedy, so that one message always gets one score.
            reply = await judge.post("chat/completions", json={**body, "temperature": 0.7 if attempt else 0.0})
            reply.raise_for_status()
            choice = reply.json()["choices"][0]
            found = re.search(wanted, choice["message"]["content"] or "", re.DOTALL | re.IGNORECASE)
            if found and choice["finish_reason"] == "stop":
                return found[1].strip()
            problem = f"unusable reply: {choice['message']['content']!r:.200}"
        except httpx.HTTPError as error:
            problem = repr(error)
        if attempt + 1 < ATTEMPTS:
            await asyncio.sleep(min(2**attempt, 60))
    raise RuntimeError(f"the judge gave no verdict in {ATTEMPTS} attempts, the last: {problem}")


def last_message(trajectory: Trajectory) -> str:
    """The text the agent ended with, or nothing when it was cut off or its last act was a tool call."""
    if not trajectory.traces or trajectory.traces[-1].finish_reason != "stop":
        return ""
    message = trajectory.traces[-1].response_messages[-1]
    text = message.get("content") or ""
    if isinstance(text, list):
        text = "".join(part.get("text", "") for part in text)
    return "" if message.get("tool_calls") else text.rsplit("</think>", 1)[-1].strip()


def context_edits(trajectory: Trajectory) -> int:
    """How often the model edited its context: pi-clm tells it the number of each edit in the next request."""
    prompts = json.dumps([[trace.prompt_messages, trace.response_messages] for trace in trajectory.traces])
    return max(map(int, re.findall(r"\[LIVE CONTEXT\] Applied revision (\d+)", prompts)), default=0)
