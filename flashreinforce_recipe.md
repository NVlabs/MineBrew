# FlashREINFORCE Single-Rollout Recipe with Trace-Aware Reduction

This recipe uses cross-prompt batch reward centering, exactly one rollout per prompt, token importance sampling, a rollout-level trust gate, and trace-aware gradient reduction. It replaces the previous same-prompt group baseline and introduces explicit trace boundaries for harness rollouts, including those split by context compaction.

## 1. Gradient estimator

For a batch of \(B\) prompts, sample exactly one rollout per prompt. Rollout \(i\) contains \(C_i\) valid policy traces; trace \(c\) contains \(T_{i,c}\) valid policy tokens.

\[
\boxed{
\hat g=
\frac{1}{B}\sum_{i=1}^{B}
m_i A_i
\frac{1}{C_i}\sum_{c=1}^{C_i}
\frac{1}{T_{i,c}}\sum_{t=1}^{T_{i,c}}
\rho_{i,c,t}s_{i,c,t}
}
\]

\[
s_{i,c,t}=\nabla_\theta\log\pi_\theta(a_{i,c,t}\mid h_{i,c,t}).
\]

For gradient ascent, update \(\theta\leftarrow\theta+\eta\hat g\).

| Term | Meaning and use |
|---|---|
| \(B,i\) | Number of prompts and prompt index. Each prompt has one rollout; the outer mean gives each prompt equal weight. |
| \(C_i,c\) | Number of nonempty policy traces in rollout \(i\) and trace index. Average trace contributions within each rollout. |
| \(T_{i,c},t\) | Number of valid policy tokens in trace \(c\) and token index. Average token contributions within each trace. Exclude padding and non-policy tokens. |
| \(a_{i,c,t},h_{i,c,t}\) | Sampled token and its actual preceding trace history, including relevant environment/tool context and any compacted context. |
| \(\pi_\theta\) | Current learner policy; recompute differentiable log probabilities on stored traces. |
| \(\mu_{i,c,t}\) | Behavior probability of the sampled token at its actual history. Stored behavior probabilities are fixed training data. |
| \(s_{i,c,t}\) | Parameter-space update direction for increasing the sampled token's log probability. |
| \(A_i\) | Batch-centered outcome reward; shared by every trace and valid policy token in rollout \(i\). |
| \(\rho_{i,c,t}\) | Token-level importance ratio; locally corrects behavior-to-learner action-distribution mismatch. |
| \(m_i\) | Binary, stop-gradient rollout mask; admits or rejects all traces of the rollout together. |

A trace is a policy-token segment associated with its actual harness context. Context compaction may create another trace without creating another rollout or another reward sample. Copied context, tool outputs, and other non-policy tokens are not counted as policy tokens. Count each included generated policy token once; do not count it again when it appears as context in a later trace.

Exclude empty traces before defining \(C_i\). The formulas assume \(C_i\ge 1\) and \(T_{i,c}\ge 1\). A rollout with no valid policy tokens requires an explicit invalid-sample handling policy rather than silently dividing by zero or changing batch denominators.

## 2. Batch-centered advantage and token IS

For outcome reward \(R_i\), compute the baseline over the original complete rollout batch:

\[
\bar R_{\mathrm{batch}}=\frac{1}{B}\sum_{j=1}^{B}R_j,
\qquad
A_i=R_i-\bar R_{\mathrm{batch}}.
\]

Each rollout contributes exactly one reward to this mean, regardless of its trace count or token count. All traces in a rollout share the same advantage.

Do not compute a same-prompt group baseline, and do not divide by reward standard deviation. For batch rewards \((1,0,0)\), the advantages are \((2/3,-1/3,-1/3)\), with the rewards belonging to three different prompts. A batch with identical rewards provides zero advantage; with batch size one, the advantage is always zero. Unlike a single-rollout same-prompt baseline, a multi-prompt batch baseline need not produce zero advantages.

Compute the baseline before gating, using the original complete batch, including subsequently rejected rollouts.

The untruncated token importance ratio is

\[
\rho_{i,c,t}=
\frac{\pi_\theta(a_{i,c,t}\mid h_{i,c,t})}{\mu_{i,c,t}}
=
\exp\bigl(\log\pi_\theta(a_{i,c,t}\mid h_{i,c,t})-\log\mu_{i,c,t}\bigr).
\]

The numerator comes from the current learner forward pass; the denominator comes from rollout-time sampling, for example vLLM. Match the actual sampling distribution, including temperature and filtering conventions. Exact IS also requires behavior support to cover learner support. Token IS corrects actions at stored histories, not the distribution of histories themselves.

Recompute learner log probabilities using each trace's actual stored context. Do not concatenate earlier traces into a history the policy did not see after context compaction.

## 3. Rollout trust gate and trace-aware reduction

For each sampled token, let \(p=\mu_{i,c,t}\) and \(u=\pi_\theta(a_{i,c,t}\mid h_{i,c,t})\). Compute the sampled-action Bernoulli KL proxy:

\[
d_{i,c,t}=p\log\frac{p}{u}+(1-p)\log\frac{1-p}{1-u}.
\]

Preserve the original gate's token-weighted sequence statistic by averaging across all valid policy tokens in the rollout:

\[
\bar D_i=
\frac{\sum_{c=1}^{C_i}\sum_{t=1}^{T_{i,c}}d_{i,c,t}}
{\sum_{c=1}^{C_i}T_{i,c}},
\qquad
m_i=\mathbf 1[\bar D_i\le\delta],
\qquad \delta=0.01.
\]

A rejected rollout contributes zero gradient for all its traces and tokens. The gate uses current probabilities but is not differentiated. This proxy is not full-vocabulary KL; passing the gate does not certify a strict KL bound. It is not PPO ratio clipping.

The gate statistic remains token-weighted; gradient reduction is trace-balanced. Changing the gate to a trace-balanced statistic would be a separate change to this recipe.

Gradient/loss reduction order:

1. Token mean: average valid policy-token contributions within each trace, using \(1/T_{i,c}\).
2. Trace mean: average trace contributions within each rollout, using \(1/C_i\).
3. Rollout mean: average rollouts within each prompt. This is an identity operation because each prompt has exactly one rollout.
4. Batch mean: average prompt contributions across the batch, using \(1/B\).

```text
token mean -> trace mean -> rollout mean -> batch mean
```

Do not flatten all traces into a single rollout-wide token mean:

\[
\frac{1}{C_i}\sum_c\frac{1}{T_{i,c}}\sum_t x_{i,c,t}
\ne
\frac{\sum_c\sum_t x_{i,c,t}}{\sum_c T_{i,c}}
\quad\text{in general}.
\]

For two traces containing 100 and 900 valid policy tokens, the trace-aware reduction gives each trace half of the rollout weight, rather than 10% and 90%. Each rollout receives the same outer batch weight regardless of its trace count. These means remove explicit trace-length and trace-count weighting, but do not equalize actual gradient norms.

Keep the original denominators after rejection; do not renormalize by accepted-rollout count or discard rejected traces from the reduction denominators.

## 4. Implementable loss and workflow

Let \(\operatorname{sg}\) denote stop-gradient. A score-function loss implementing the estimator is

\[
\boxed{
\mathcal L=-\frac{1}{B}\sum_{i=1}^{B}
\operatorname{sg}(m_iA_i)
\frac{1}{C_i}\sum_{c=1}^{C_i}
\frac{1}{T_{i,c}}\sum_{t=1}^{T_{i,c}}
\operatorname{sg}(\rho_{i,c,t})
\log\pi_\theta(a_{i,c,t}\mid h_{i,c,t})
}
\]

Then \(\nabla_\theta\mathcal L=-\hat g\). Only the final learner log probability is differentiated; advantage, gate, and ratio weights are fixed during this backward pass.

Conceptual PyTorch implementation, assuming all included traces are nonempty and the rollout gates have already been computed:

```python
advantages = (rewards - rewards.mean()).detach()
rollout_losses = []

for i, traces in enumerate(batch):
    trace_losses = []
    for trace in traces:
        valid = trace.policy_token_mask
        logp = trace.learner_logp[valid]
        logmu = trace.behavior_logp[valid]
        rho = (logp - logmu).exp().detach()
        token_losses = -rho * logp
        trace_losses.append(token_losses.mean())  # token mean

    rollout_loss = torch.stack(trace_losses).mean()  # trace mean
    rollout_loss = gates[i].detach() * advantages[i] * rollout_loss
    # Rollout mean within this prompt is identity: one rollout only.
    rollout_losses.append(rollout_loss)

loss = torch.stack(rollout_losses).mean()  # batch mean
loss.backward()
```

Workflow:

1. Sample exactly one harness rollout per prompt; store rollout identity, trace boundaries, valid-token masks, behavior log probabilities, and one outcome reward per rollout.
2. Recompute learner log probabilities on each trace's actual stored context.
3. Compute batch-centered advantages, token IS ratios, and rollout-level gate masks.
4. Form token losses; apply token, trace, rollout, and batch means in that order. The rollout mean within each prompt is identity.
5. Backpropagate and minimize the loss.

For distributed training or gradient accumulation, define the logical batch consistently: compute its reward baseline over that complete batch, not independently over arbitrary microbatches or trace packs. Preserve the same logical-batch weighting when aggregating gradients, especially with unequal microbatch sizes. Token packing must retain rollout/trace identities and nested reduction weights; a global mean over packed tokens does not implement this objective.

No critic, reward-standard-deviation normalization, PPO ratio clipping, or Score Centering is included in this specification. The rollout gate and nested length reduction intentionally alter sample weighting; the estimator is not claimed to be an unbiased full on-policy gradient. Numerical clamps or extra masks, if added in production, should be documented as changes to this mathematical recipe.
