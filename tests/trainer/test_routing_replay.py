"""What the trainer hands AutoModel's routers when it replays the rollout's choice of experts."""

from types import SimpleNamespace

import pytest
import torch

router_replay = pytest.importorskip("nemo_automodel.components.moe.router_replay")

from minebrew.trainer.algorithm.experience import Experience, make_experience_batch, split_experience_batch  # noqa: E402
from minebrew.trainer.models.base import BaseModel  # noqa: E402


@pytest.fixture
def two_routers():
    router_replay.RouterReplay.clear_registry()
    yield [router_replay.RouterReplay(), router_replay.RouterReplay()]
    router_replay.RouterReplay.clear_registry()


def _sample(tokens: int, first: int) -> Experience:
    """A sample whose row for token t at layer l is the experts [first + t, 100 + l, 200]."""
    rows = torch.tensor([[[first + t, 100 + layer, 200] for layer in range(2)] for t in range(tokens)], dtype=torch.uint8)
    return Experience(sequences=torch.ones(1, tokens, dtype=torch.long), routed_experts=rows.permute(1, 2, 0)[None])


def test_each_router_gets_the_rows_of_the_tokens_in_the_order_it_sees_them(two_routers):
    batch = make_experience_batch([*split_experience_batch(_sample(3, 10)), *split_experience_batch(_sample(2, 50))])
    model = SimpleNamespace(_cp_sharder=None)

    by_router, padding = BaseModel._local_routed_experts(model, batch.routed_experts)

    assert padding.tolist() == [False, False, False, False, False, True]  # the shorter sample is padded
    assert [rows.tolist() for rows in by_router] == [
        [[10, 100 + layer, 200], [11, 100 + layer, 200], [12, 100 + layer, 200]]
        + [[50, 100 + layer, 200], [51, 100 + layer, 200], [0, 1, 2]]
        for layer in range(2)
    ]
    assert by_router[0].dtype == torch.long


def test_under_context_parallel_a_rank_gets_its_slice_of_the_rows(two_routers):
    """The sharder cuts the rows as it cut the tokens, and pads what it padded."""

    def second_half(rows, seq_dim, fill):
        padded = torch.nn.functional.pad(rows, (0, 0, 0, 0, 0, 1), value=fill)  # three tokens padded to four
        return padded[:, 2:]

    model = SimpleNamespace(_cp_sharder=SimpleNamespace(shard_token_tensor=second_half))

    by_router, padding = BaseModel._local_routed_experts(model, _sample(3, 10).routed_experts)

    assert padding.tolist() == [False, True]
    assert by_router[1].tolist() == [[12, 101, 200], [0, 1, 2]]


def test_rows_for_another_number_of_layers_stop_the_run(two_routers):
    router_replay.RouterReplay()

    with pytest.raises(ValueError, match="experts for 2 layers and the model has 3 expert routers"):
        BaseModel._local_routed_experts(SimpleNamespace(_cp_sharder=None), _sample(3, 10).routed_experts)
