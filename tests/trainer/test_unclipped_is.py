"""Numerical checks of the unclipped IS loss against flashreinforce_recipe.md and reinforce_k_recipe.md."""

from collections import Counter
from types import SimpleNamespace

import pytest
import torch

from minebrew.trainer.algorithm.experience import Experience, balance_experiences
from minebrew.trainer.models.loss import sampled_binary_kl, unclipped_is_loss
from minebrew.trainer.rollout.experience_maker import RemoteExperienceMaker


def _maker(estimator, samples):
    return SimpleNamespace(
        advantage_estimator=estimator,
        kl_ctl=SimpleNamespace(value=0.0),
        args=SimpleNamespace(
            actor=SimpleNamespace(loss_mode="unclipped_is"),
            reward=SimpleNamespace(clip_range=None),
            algo=SimpleNamespace(advantage=SimpleNamespace(gamma=1.0, lam=1.0, no_whiten=False)),
            rollout=SimpleNamespace(n_samples_per_task=samples),
        ),
    )


@pytest.mark.parametrize("shared_gate", [False, True])
def test_rollout_normalization_is_a_tensor_after_replay_batching(shared_gate):
    from minebrew.trainer.algorithm.replay_buffer import NaiveReplayBuffer

    experiences = [
        Experience(
            sequences=torch.tensor([[1, 2, 3]]),
            attention_mask=torch.ones(1, 3),
            action_mask=torch.ones(1, 2, dtype=torch.bool),
            rewards=torch.tensor([float(i)]),
            kl=torch.zeros(1, 2),
            rollout_ids=[str(i)],
            group_ids=[str(i)],
            info={"rollout_trace_kl_sum": torch.tensor([0.001])} if shared_gate else {},
        )
        for i in range(2)
    ]
    RemoteExperienceMaker.compute_advantages_and_returns(_maker("batch_mean", 1), experiences)
    buffer = NaiveReplayBuffer(sample_batch_size=1)
    for exp in experiences:
        buffer.append(exp)
    batch = buffer.collate_fn([buffer[0]]).to_device(torch.device("cpu"))
    lp = torch.full((1, 2), -0.5, requires_grad=True)
    loss, _ = unclipped_is_loss(
        lp,
        lp.detach(),
        batch.advantages,
        batch.action_mask,
        loss_weight=batch.rollout_loss_weight,
        sequence_kl=batch.rollout_sequence_kl,
        delta=0.01,
    )
    loss.backward()
    torch.testing.assert_close(lp.grad, torch.full_like(lp, 0.125))


def test_loss_is_the_recipe_estimator_with_unequal_groups_and_a_rejected_rollout():
    # Prompt x has rewards (1, 0, 0), so its advantages are (2/3, -1/3, -1/3).
    specs = [("x", 2, 1.0), ("x", 3, 0.0), ("x", 1, 0.0), ("y", 2, 1.0), ("y", 4, 0.5)]
    experiences = [
        Experience(
            action_mask=torch.ones(1, n, dtype=torch.bool),
            rewards=torch.tensor([reward]),
            kl=torch.zeros(1, n),
            rollout_ids=[str(k)],
            group_ids=[prompt],
        )
        for k, (prompt, n, reward) in enumerate(specs)
    ]
    RemoteExperienceMaker.compute_advantages_and_returns(_maker("dr_grpo", 2), experiences)
    torch.testing.assert_close(
        torch.stack([exp.advantages[0, 0] for exp in experiences[:3]]), torch.tensor([2 / 3, -1 / 3, -1 / 3])
    )

    torch.manual_seed(0)
    logits = torch.randn(8, dtype=torch.float64, requires_grad=True)
    log_softmax = logits.log_softmax(-1)
    # The third rollout's sampler is far from the learner and must fail the gate.
    shifts = [0.05, 0.0, 3.0, -0.05, 0.02]
    group_size, group_reward = Counter(p for p, _, _ in specs), Counter()
    for prompt, _, reward in specs:
        group_reward[prompt] += reward
    loss = reference = 0
    admitted = []
    for exp, shift, (prompt, n, reward) in zip(experiences, shifts, specs):
        log_pi = log_softmax[torch.randint(8, (1, n))]
        log_mu = log_pi.detach() - shift
        part, _ = unclipped_is_loss(
            log_pi, log_mu, exp.advantages, exp.action_mask, loss_weight=exp.rollout_loss_weight, delta=0.01
        )
        loss = loss + part

        # Independent transcription of the recipe's boxed loss.
        mu, pi = log_mu.exp(), log_pi.detach().exp()
        d = mu * (mu / pi).log() + (1 - mu) * ((1 - mu) / (1 - pi)).log()
        m = float(d.mean() <= 0.01)
        advantage = reward - group_reward[prompt] / group_size[prompt]
        rho = (log_pi.detach() - log_mu).exp()
        reference = reference - m * advantage / n * (rho * log_pi).sum() / group_size[prompt] / len(group_size)
        admitted.append(m)
    assert admitted == [1, 1, 0, 1, 1]
    torch.testing.assert_close(loss, reference)
    actual_grad = torch.autograd.grad(loss, logits, retain_graph=True)[0]
    torch.testing.assert_close(actual_grad, torch.autograd.grad(reference, logits)[0])


def test_loss_is_the_single_rollout_recipe_estimator_with_split_traces():
    # Three prompts with rewards (1, 0, 0): advantages (2/3, -1/3, -1/3). Rollout a was split into
    # traces of 1 and 3 tokens; rollout c's sampler is far from the learner and must fail the gate.
    specs = [("a", 1, 1.0, 0.02), ("a", 3, 1.0, -0.03), ("b", 2, 0.0, 0.05), ("c", 4, 0.0, 3.0)]
    torch.manual_seed(0)
    logits = torch.randn(8, dtype=torch.float64, requires_grad=True)
    log_softmax = logits.log_softmax(-1)
    log_pis = [log_softmax[torch.randint(8, (1, n))] for _, n, _, _ in specs]
    log_mus = [log_pi.detach() - shift for log_pi, (*_, shift) in zip(log_pis, specs)]
    experiences = [
        Experience(
            action_mask=torch.ones(1, n, dtype=torch.bool),
            rewards=torch.tensor([reward]),
            kl=torch.zeros(1, n),
            rollout_ids=[rid],
            group_ids=[rid],
            info={"rollout_trace_kl_sum": sampled_binary_kl(log_pi, log_mu).sum(-1).float()},
        )
        for (rid, n, reward, _), log_pi, log_mu in zip(specs, log_pis, log_mus)
    ]
    RemoteExperienceMaker.compute_advantages_and_returns(_maker("batch_mean", 1), experiences)
    loss = 0
    for exp, log_pi, log_mu in zip(experiences, log_pis, log_mus):
        part, _ = unclipped_is_loss(
            log_pi,
            log_mu,
            exp.advantages,
            exp.action_mask,
            loss_weight=exp.rollout_loss_weight,
            sequence_kl=exp.rollout_sequence_kl,
            delta=0.01,
        )
        loss = loss + part

    # Independent transcription of the boxed loss: token mean, trace mean, then batch mean.
    reference = 0
    admitted = []
    for rid, advantage in (("a", 2 / 3), ("b", -1 / 3), ("c", -1 / 3)):
        traces = [(log_pi, log_mu) for spec, log_pi, log_mu in zip(specs, log_pis, log_mus) if spec[0] == rid]
        mu = torch.cat([log_mu for _, log_mu in traces], -1).exp()
        pi = torch.cat([log_pi.detach() for log_pi, _ in traces], -1).exp()
        d = mu * (mu / pi).log() + (1 - mu) * ((1 - mu) / (1 - pi)).log()
        m = float(d.mean() <= 0.01)  # token-weighted over the whole rollout
        trace_means = [((log_pi.detach() - log_mu).exp() * log_pi).mean() for log_pi, log_mu in traces]
        reference = reference - m * advantage * torch.stack(trace_means).mean() / 3
        admitted.append(m)
    assert admitted == [1, 1, 0]
    torch.testing.assert_close(loss, reference)
    actual_grad = torch.autograd.grad(loss, logits, retain_graph=True)[0]
    torch.testing.assert_close(actual_grad, torch.autograd.grad(reference, logits)[0])


def test_gate_matches_equation_and_rejects_complete_trajectory():
    current = torch.tensor([[-0.2, -0.3, float("nan")], [-3.0, -2.0, -1.0]], dtype=torch.float64, requires_grad=True)
    behavior = torch.tensor([[-0.21, -0.31, float("nan")], [-0.2, -0.2, -0.2]], dtype=torch.float64)
    mask = torch.tensor([[True, True, False], [True, True, True]])
    adv = torch.tensor([[0.5] * 3, [-0.5] * 3])
    loss, metrics = unclipped_is_loss(
        current, behavior, adv, mask, loss_weight=torch.tensor([1 / 4, 1 / 6]), delta=0.003
    )
    expected = -(0.5 * (current[0, :2].detach() - behavior[0, :2]).exp() * current[0, :2]).sum() / 4
    torch.testing.assert_close(loss, expected)
    grad = torch.autograd.grad(loss, current)[0]
    assert metrics["rollout_acceptance"] == 0.5
    assert metrics["policy_clip_ratio"] == 0.6  # the rejected row's 3 of 5 action tokens
    assert torch.isfinite(grad).all()
    assert torch.count_nonzero(grad[1]) == 0
    assert grad[0, 2] == 0


def test_token_kl_penalty_adds_the_reinforce_k_term():
    current = torch.tensor([[-0.2, -0.9, float("nan")], [-3.0, -2.0, -1.0]], dtype=torch.float64, requires_grad=True)
    behavior = torch.tensor([[-0.3, -0.5, float("nan")], [-0.2, -0.2, -0.2]], dtype=torch.float64)
    mask = torch.tensor([[True, True, False], [True, True, True]])
    adv = torch.tensor([[0.5] * 3, [-0.5] * 3], dtype=torch.float64)
    weight = torch.tensor([1 / 4, 1 / 6], dtype=torch.float64)
    log_rho = (current.detach() - behavior).nan_to_num()

    # reinforce_k_recipe.md: no gate, and every token ascends along (A * rho - beta * log rho) * s.
    loss, metrics = unclipped_is_loss(current, behavior, adv, mask, loss_weight=weight, delta=float("inf"), beta=0.1)
    grad = torch.autograd.grad(loss, current)[0]
    torch.testing.assert_close(grad, -(adv * log_rho.exp() - 0.1 * log_rho) * weight[:, None] * mask)
    assert metrics["rollout_acceptance"] == 1
    torch.testing.assert_close(metrics["token_reverse_kl"], (0.5 * log_rho[mask] ** 2).mean())

    # With the gate on, a rejected rollout loses its reward term and keeps the pull toward its sampler.
    gated, metrics = unclipped_is_loss(current, behavior, adv, mask, loss_weight=weight, delta=0.003, beta=0.1)
    assert metrics["rollout_acceptance"] == 0
    torch.testing.assert_close(torch.autograd.grad(gated, current)[0], 0.1 * log_rho * weight[:, None] * mask)


@pytest.mark.parametrize("estimator", ["batch_mean", "dr_grpo"])
def test_split_rollout_baseline_and_normalization_survive_microbatches_and_dp(estimator):
    experiences = []
    for rid, n, reward, kl_sum in [("a", 2, 1.0, 0.001), ("a", 4, 1.0, 0.011), ("b", 3, 0.0, 0.06)]:
        mask = torch.ones(1, n, dtype=torch.bool)
        experiences.append(
            Experience(
                action_mask=mask,
                rewards=torch.tensor([reward]),
                kl=torch.zeros(1, n),
                rollout_ids=[rid],
                group_ids=["prompt" if estimator == "dr_grpo" else rid],
                info={"rollout_trace_kl_sum": torch.tensor([kl_sum])},
            )
        )
    samples = 2 if estimator == "dr_grpo" else 1
    RemoteExperienceMaker.compute_advantages_and_returns(_maker(estimator, samples), experiences)
    # Rollout a's two traces each get half its weight, 1/(2 rollouts * 2 traces * T), not 1/(2 * 6 tokens);
    # its gate stays the token-weighted (0.001 + 0.011) / 6.
    for exp, expected_adv, expected_weight, expected_kl in zip(
        experiences, [0.5, 0.5, -0.5], [1 / 8, 1 / 16, 1 / 6], [0.002, 0.002, 0.02]
    ):
        torch.testing.assert_close(exp.advantages, torch.full_like(exp.advantages, expected_adv))
        assert exp.rollout_loss_weight.item() == pytest.approx(expected_weight)
        assert exp.rollout_sequence_kl.item() == pytest.approx(expected_kl)
    scalar = torch.tensor(-0.7, requires_grad=True)
    loss = 0
    for exp in experiences:
        part, _ = unclipped_is_loss(
            scalar.expand_as(exp.advantages),
            torch.full_like(exp.advantages, -0.8),
            exp.advantages,
            exp.action_mask,
            loss_weight=exp.rollout_loss_weight,
            sequence_kl=exp.rollout_sequence_kl,
            delta=0.01,
            dp_size=2,
        )
        loss = loss + part / 2  # Simulated FSDP averaging.
    loss.backward()
    assert scalar.grad.item() == pytest.approx(-0.25 * torch.exp(torch.tensor(0.1)).item())


def test_group_baseline_compares_rewards_within_each_prompt():
    experiences = [
        Experience(
            action_mask=torch.ones(1, i + 1, dtype=torch.bool),
            rewards=torch.tensor([reward]),
            kl=torch.zeros(1, i + 1),
            rollout_ids=[str(i)],
            group_ids=[str(i // 2)],
        )
        for i, reward in enumerate([0.2, 0.4, 0.8, 1.0])
    ]
    RemoteExperienceMaker.compute_advantages_and_returns(_maker("dr_grpo", 2), experiences)
    for exp, advantage in zip(experiences, [-0.1, 0.1, -0.1, 0.1]):
        current = torch.full_like(exp.advantages, -0.7, requires_grad=True)
        loss, _ = unclipped_is_loss(
            current,
            current.detach(),
            exp.advantages,
            exp.action_mask,
            loss_weight=exp.rollout_loss_weight,
            delta=0.01,
        )
        # Both prompts have the same reward spread despite very different difficulty.
        expected = torch.full_like(current, -advantage / (4 * current.numel()))
        torch.testing.assert_close(torch.autograd.grad(loss, current)[0], expected)


def test_dp_balancing_keeps_only_complete_prompt_groups():
    args = SimpleNamespace(
        actor=SimpleNamespace(num_nodes=1, num_gpus_per_node=2, loss_mode="unclipped_is"),
        fsdp=SimpleNamespace(cp_size=1, tp_size=1),
    )
    # Two DP ranks need an even trace count; rollout b0 was split into two segments.
    layout = [("a", "a0"), ("a", "a1"), ("b", "b0"), ("b", "b0"), ("b", "b1"), ("c", "c0"), ("c", "c1")]
    samples = [Experience(total_length=torch.tensor([4]), group_ids=[g], rollout_ids=[r]) for g, r in layout]
    balanced = balance_experiences(samples, args)
    kept, total = Counter(s.group_ids[0] for s in balanced), Counter(g for g, _ in layout)
    assert balanced and len(balanced) % 2 == 0
    assert all(kept[group] == total[group] for group in kept)
