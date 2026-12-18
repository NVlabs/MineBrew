"""What the trainer reads from a model's config before it builds the model."""

from types import SimpleNamespace

import pytest

from minebrew.trainer.models import base


@pytest.mark.parametrize(
    ("config", "moe"),
    [
        (SimpleNamespace(architectures=["Qwen3_5ForConditionalGeneration"]), False),
        (SimpleNamespace(architectures=["Qwen4MoeForConditionalGeneration"]), True),
        (SimpleNamespace(architectures=["Wrapper"], text_config=SimpleNamespace(num_experts=256)), True),
        (SimpleNamespace(architectures=["Wrapper"], num_local_experts=1), False),
    ],
)
def test_a_mixture_of_experts_is_told_by_its_name_or_its_expert_count(monkeypatch, config, moe):
    monkeypatch.setattr(base, "load_config", lambda pretrain: config)

    assert base._detect_moe_arch("unused") is moe


def test_a_config_that_cannot_be_read_stops_the_run(tmp_path):
    """It used to read as a dense text model, and the run went on to build the wrong thing."""
    for probe in (base._detect_moe_arch, base._will_use_hf_model, base._mtp_off_kwargs, base.is_vlm_model):
        with pytest.raises((OSError, ValueError)):
            probe(str(tmp_path))
