import pytest

from minebrew import datasets
from minebrew.task import TaskSpec
from minebrew.trajectory import BUILDERS


def test_builders_lists_the_built_in_builders() -> None:
    assert BUILDERS.names() == ["per_request", "prefix_merging", "prefix_merging_exclude_compaction"]
    assert BUILDERS.resolve("per_request")().__class__.__name__ == "PerRequestBuilder"


@pytest.mark.parametrize(
    ("strategy", "refusal"),
    [
        ("per_request", r"per_request takes no options: remove end_of_turn_token from \[builder\] config"),
        ("prefix_merging", "unexpected keyword argument 'end_of_turn_token'"),
        ("prefix_merging_exclude_compaction", "unexpected keyword argument 'end_of_turn_token'"),
    ],
)
def test_a_mistyped_option_of_a_built_in_builder_stops_the_launch(strategy, refusal) -> None:
    task = TaskSpec(
        instruction="Fix it.",
        runtime={"image": "fake"},
        agent={"harness": "pi", "model_name": "openai/policy"},
        builder={"strategy": strategy, "config": {"end_of_turn_token": 5}},
        evaluator={"strategy": "session_completed"},
        metadata={"task_name": "fix"},
    )

    with pytest.raises(SystemExit, match=f"Task fix: .*{refusal}"):
        datasets.check([task])
