# FlashREINFORCE Group-Rollout Recipe with Trace-Aware Reduction

FlashREINFORCE compares several rollouts of the same prompt, applies token importance sampling and
gates each rollout by its divergence from the learner. The reduction preserves trace boundaries,
including splits caused by context compaction.

## 1. Gradient estimator

For a batch of \(Q\) prompts, sample \(G_q\ge 2\) rollouts for prompt \(q\). Rollout \(k\) of prompt \(q\) contains \(C_{q,k}\) valid policy traces; trace \(c\) contains \(T_{q,k,c}\) valid policy tokens.

\[
\boxed{
\hat g=
\frac{1}{Q}\sum_{q=1}^{Q}
\frac{1}{G_q}\sum_{k=1}^{G_q}
m_{q,k}A_{q,k}
\frac{1}{C_{q,k}}\sum_{c=1}^{C_{q,k}}
\frac{1}{T_{q,k,c}}\sum_{t=1}^{T_{q,k,c}}
\rho_{q,k,c,t}s_{q,k,c,t}
}
\]

\[
s_{q,k,c,t}=\nabla_\theta\log\pi_\theta(a_{q,k,c,t}\mid h_{q,k,c,t}).
\]

For gradient ascent, update \(\theta\leftarrow\theta+\eta\hat g\).

| Term | Meaning and use |
|---|---|
| \(Q,q\) | Number of prompts and prompt index. The outer mean gives each prompt equal weight. |
| \(G_q,k\) | Number of rollouts sampled for prompt \(q\) and rollout index. Average rollout contributions within each prompt. |
| \(C_{q,k},c\) | Number of nonempty policy traces in rollout \(k\) and trace index. Average trace contributions within each rollout. |
| \(T_{q,k,c},t\) | Number of valid policy tokens in trace \(c\) and token index. Average token contributions within each trace. Exclude padding and non-policy tokens. |
| \(a_{q,k,c,t},h_{q,k,c,t}\) | Sampled token and its actual preceding trace history, including relevant environment/tool context and any compacted context. |
| \(\pi_\theta\) | Current learner policy; recompute differentiable log probabilities on stored traces. |
| \(\mu_{q,k,c,t}\) | Behavior probability of the sampled token at its actual history. Stored behavior probabilities are fixed training data. |
| \(s_{q,k,c,t}\) | Parameter-space update direction for increasing the sampled token's log probability. |
| \(A_{q,k}\) | Group-centered outcome reward; shared by every trace and valid policy token in the rollout. |
| \(\rho_{q,k,c,t}\) | Token-level importance ratio; locally corrects behavior-to-learner action-distribution mismatch. |
| \(m_{q,k}\) | Binary, stop-gradient rollout mask; admits or rejects all traces of the rollout together. |

A trace is a policy-token segment associated with its actual harness context. Context compaction may create another trace without creating another rollout or another reward sample. Copied context, tool outputs, and other non-policy tokens are not counted as policy tokens. Count each included generated policy token once; do not count it again when it appears as context in a later trace.

Exclude empty traces before defining \(C_{q,k}\). The formulas assume \(G_q\ge 2\), \(C_{q,k}\ge 1\) and \(T_{q,k,c}\ge 1\). A rollout with no valid policy tokens requires an explicit invalid-sample handling policy rather than silently dividing by zero or changing group or batch denominators.

## 2. Group-centered advantage and token IS

For outcome reward \(R_{q,k}\), compute the baseline over the complete group of rollouts sampled for the same prompt:

\[
\bar R_q=\frac{1}{G_q}\sum_{j=1}^{G_q}R_{q,j},
\qquad
A_{q,k}=R_{q,k}-\bar R_q.
\]

Each rollout contributes exactly one reward to its group mean, regardless of its trace count or token count. All traces in a rollout share the same advantage. The mean includes the rollout's own reward, which makes \(A_{q,k}\) the leave-one-out advantage scaled by \((G_q-1)/G_q\).

The baseline compares a rollout only with other attempts at the same prompt, so prompt difficulty cancels out of the advantage.

Do not center across prompts, and do not divide by reward standard deviation. For a group with rewards \((1,0,0)\), the advantages are \((2/3,-1/3,-1/3)\), with the three rewards belonging to the same prompt. A group with identical rewards gives every one of its rollouts zero advantage and adds no gradient. A sampler may replace such groups with fresh prompts before the batch is formed; \(Q\) then counts the groups trained on. With \(G_q=1\) the advantage is always zero.

Compute the baseline before gating, using the complete group, including subsequently rejected rollouts.

The untruncated token importance ratio is

\[
\rho_{q,k,c,t}=
\frac{\pi_\theta(a_{q,k,c,t}\mid h_{q,k,c,t})}{\mu_{q,k,c,t}}
=
\exp\bigl(\log\pi_\theta(a_{q,k,c,t}\mid h_{q,k,c,t})-\log\mu_{q,k,c,t}\bigr).
\]

The numerator comes from the current learner forward pass; the denominator comes from rollout-time sampling, for example vLLM. Match the actual sampling distribution, including temperature and filtering conventions. Exact IS also requires behavior support to cover learner support. Token IS corrects actions at stored histories, not the distribution of histories themselves.

Recompute learner log probabilities using each trace's actual stored context. Do not concatenate earlier traces into a history the policy did not see after context compaction.

## 3. Rollout trust gate and trace-aware reduction

For each sampled token, let \(p=\mu_{q,k,c,t}\) and \(u=\pi_\theta(a_{q,k,c,t}\mid h_{q,k,c,t})\). Compute the sampled-action Bernoulli KL proxy:

\[
d_{q,k,c,t}=p\log\frac{p}{u}+(1-p)\log\frac{1-p}{1-u}.
\]

Preserve the original gate's token-weighted sequence statistic by averaging across all valid policy tokens in the rollout:

\[
\bar D_{q,k}=
\frac{\sum_{c=1}^{C_{q,k}}\sum_{t=1}^{T_{q,k,c}}d_{q,k,c,t}}
{\sum_{c=1}^{C_{q,k}}T_{q,k,c}},
\qquad
m_{q,k}=\mathbf 1[\bar D_{q,k}\le\delta],
\qquad \delta=0.01.
\]

A rejected rollout contributes zero gradient for all its traces and tokens. The gate is decided per rollout, so a group can keep some rollouts and lose others. The gate uses current probabilities but is not differentiated. This proxy is not full-vocabulary KL; passing the gate does not certify a strict KL bound. It is not PPO ratio clipping.

The gate statistic remains token-weighted; gradient reduction is trace-balanced. Changing the gate to a trace-balanced statistic would be a separate change to this recipe.

Gradient/loss reduction order:

1. Token mean: average valid policy-token contributions within each trace, using \(1/T_{q,k,c}\).
2. Trace mean: average trace contributions within each rollout, using \(1/C_{q,k}\).
3. Rollout mean: average rollout contributions within each prompt, using \(1/G_q\).
4. Batch mean: average prompt contributions across the batch, using \(1/Q\).

```text
token mean -> trace mean -> rollout mean -> batch mean
```

Do not flatten all traces into a single rollout-wide token mean:

\[
\frac{1}{C_{q,k}}\sum_c\frac{1}{T_{q,k,c}}\sum_t x_{q,k,c,t}
\ne
\frac{\sum_c\sum_t x_{q,k,c,t}}{\sum_c T_{q,k,c}}
\quad\text{in general}.
\]

For two traces containing 100 and 900 valid policy tokens, the trace-aware reduction gives each trace half of the rollout weight, rather than 10% and 90%. Each rollout receives the same weight within its prompt regardless of its trace count, and each prompt receives the same batch weight regardless of its group size. These means remove explicit trace-length, trace-count, and group-size weighting, but do not equalize actual gradient norms.

Keep the original denominators after rejection; do not renormalize \(G_q\) or \(Q\) by accepted-rollout count or discard rejected traces from the reduction denominators.

## 4. Implementable loss and workflow

Let \(\operatorname{sg}\) denote stop-gradient. A score-function loss implementing the estimator is

\[
\boxed{
\mathcal L=-\frac{1}{Q}\sum_{q=1}^{Q}
\frac{1}{G_q}\sum_{k=1}^{G_q}
\operatorname{sg}(m_{q,k}A_{q,k})
\frac{1}{C_{q,k}}\sum_{c=1}^{C_{q,k}}
\frac{1}{T_{q,k,c}}\sum_{t=1}^{T_{q,k,c}}
\operatorname{sg}(\rho_{q,k,c,t})
\log\pi_\theta(a_{q,k,c,t}\mid h_{q,k,c,t})
}
\]

Then \(\nabla_\theta\mathcal L=-\hat g\). Only the final learner log probability is differentiated; advantage, gate, and ratio weights are fixed during this backward pass.

Conceptual PyTorch implementation, assuming all included traces are nonempty and the rollout gates have already been computed:

```python
prompt_losses = []

for rollouts in batch:  # one entry per prompt
    rewards = torch.stack([rollout.reward for rollout in rollouts])
    advantages = (rewards - rewards.mean()).detach()  # same-prompt baseline
    rollout_losses = []
    for rollout, advantage in zip(rollouts, advantages):
        trace_losses = []
        for trace in rollout.traces:
            valid = trace.policy_token_mask
            logp = trace.learner_logp[valid]
            logmu = trace.behavior_logp[valid]
            rho = (logp - logmu).exp().detach()
            token_losses = -rho * logp
            trace_losses.append(token_losses.mean())  # token mean

        rollout_loss = torch.stack(trace_losses).mean()  # trace mean
        rollout_losses.append(rollout.gate.detach() * advantage * rollout_loss)

    prompt_losses.append(torch.stack(rollout_losses).mean())  # rollout mean

loss = torch.stack(prompt_losses).mean()  # batch mean
loss.backward()
```

Workflow:

1. Sample \(G_q\) harness rollouts per prompt; store prompt and rollout identity, trace boundaries, valid-token masks, behavior log probabilities, and one outcome reward per rollout.
2. Recompute learner log probabilities on each trace's actual stored context.
3. Compute group-centered advantages, token IS ratios, and rollout-level gate masks.
4. Form token losses; apply token, trace, rollout, and batch means in that order.
5. Backpropagate and minimize the loss.

For distributed training or gradient accumulation, keep every prompt's group whole: compute its baseline over all \(G_q\) rollouts of that prompt, not over the subset that lands in one microbatch or trace pack. Preserve the same logical-batch weighting when aggregating gradients, especially with unequal microbatch sizes. Token packing must retain prompt/rollout/trace identities and nested reduction weights; a global mean over packed tokens does not implement this objective.

No critic, reward-standard-deviation normalization, PPO ratio clipping, or Score Centering is included in this specification. The rollout gate and nested length reduction intentionally alter sample weighting; the estimator is not claimed to be an unbiased full on-policy gradient. Numerical clamps or extra masks, if added in production, should be documented as changes to this mathematical recipe.
