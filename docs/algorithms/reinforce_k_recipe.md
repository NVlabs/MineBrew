# REINFORCE-K Group-Rollout Recipe with Trace-Aware Reduction

REINFORCE-K uses a same-prompt reward baseline and untruncated token importance sampling.
It replaces the [FlashREINFORCE](flashreinforce_recipe.md) rollout gate with a reverse-KL penalty on each
sampled token. Both recipes preserve trace boundaries when averaging gradients.

## 1. Gradient estimator

For a batch of \(Q\) prompts, sample \(G_q\ge 2\) rollouts for prompt \(q\). Rollout \(k\) of prompt \(q\) contains \(C_{q,k}\) valid policy traces; trace \(c\) contains \(T_{q,k,c}\) valid policy tokens.

\[
\boxed{
\hat g=
\frac{1}{Q}\sum_{q=1}^{Q}
\frac{1}{G_q}\sum_{k=1}^{G_q}
\frac{1}{C_{q,k}}\sum_{c=1}^{C_{q,k}}
\frac{1}{T_{q,k,c}}\sum_{t=1}^{T_{q,k,c}}
\bigl(A_{q,k}\rho_{q,k,c,t}-\beta\,\ell_{q,k,c,t}\bigr)s_{q,k,c,t}
}
\]

\[
s_{q,k,c,t}=\nabla_\theta\log\pi_\theta(a_{q,k,c,t}\mid h_{q,k,c,t}),
\qquad
\ell_{q,k,c,t}=\log\rho_{q,k,c,t}
=\log\pi_\theta(a_{q,k,c,t}\mid h_{q,k,c,t})-\log\mu_{q,k,c,t}.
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
| \(\mu_{q,k,c,t}\) | Behavior probability of the sampled token at its actual history, as recorded by the rollout engine. Stored behavior probabilities are fixed training data. |
| \(s_{q,k,c,t}\) | Parameter-space update direction for increasing the sampled token's log probability. |
| \(A_{q,k}\) | Group-centered outcome reward; shared by every trace and valid policy token in the rollout. It multiplies the IS term only, never the penalty. |
| \(\rho_{q,k,c,t}\) | Token-level importance ratio; locally corrects behavior-to-learner action-distribution mismatch. Never clipped, capped, or masked. |
| \(\ell_{q,k,c,t}\) | Log of the importance ratio: how far the learner's log probability of the sampled token has moved from the recorded one. |
| \(\beta\) | Penalty coefficient, \(10^{-3}\). Sets how hard each token is pulled back toward its recorded probability. |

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

Do not center across prompts, and do not divide by reward standard deviation. For a group with rewards \((1,0,0)\), the advantages are \((2/3,-1/3,-1/3)\), with the three rewards belonging to the same prompt. A group with identical rewards gives every one of its rollouts zero advantage, and those rollouts then contribute only the penalty. A sampler may replace such groups with fresh prompts before the batch is formed; \(Q\) then counts the groups trained on. With \(G_q=1\) the advantage is always zero.

The untruncated token importance ratio is

\[
\rho_{q,k,c,t}=
\frac{\pi_\theta(a_{q,k,c,t}\mid h_{q,k,c,t})}{\mu_{q,k,c,t}}
=
\exp(\ell_{q,k,c,t}).
\]

The numerator comes from the current learner forward pass; the denominator comes from rollout-time sampling, for example vLLM. Match the actual sampling distribution, including temperature and filtering conventions. Exact IS also requires behavior support to cover learner support.

Recompute learner log probabilities using each trace's actual stored context. Do not concatenate earlier traces into a history the policy did not see after context compaction.

Token IS corrects the choice of each token at its stored history. The histories themselves were still written by the rollout policy, so the correction is first-order and stays accurate only while learner and rollout policy are close. Section 3 penalizes divergence from the rollout policy.

## 3. Reverse-KL penalty and trace-aware reduction

Every valid policy token adds

\[
\kappa_{q,k,c,t}=\frac{\beta}{2}\,\ell_{q,k,c,t}^{2},
\qquad \beta=10^{-3}.
\]

Its gradient is \(\beta\,\ell_{q,k,c,t}\,s_{q,k,c,t}\), which is the \(-\beta\ell s\) term of \(\hat g\). A token whose learner log probability has risen above the recorded one is pushed back down, and one that has fallen is pushed back up. A token with \(\rho=1\) gets no push.

Rollout tokens are drawn from \(\mu\), so a plain average over them estimates an expectation under \(\mu\) without importance weights. Using \(\mathbb E_\mu[\rho]=1\):

\[
D_{\mathrm{KL}}(\mu\,\|\,\pi_\theta)
=\mathbb E_\mu[\rho-1-\ell]
\approx\mathbb E_\mu\!\left[\tfrac12\ell^2\right],
\qquad
\operatorname{Var}_\mu(\rho)
=\mathbb E_\mu\!\left[(\rho-1)^2\right]
\approx\mathbb E_\mu\!\left[\ell^2\right].
\]

Both approximations are second-order in \(\ell\) and hold while no single ratio is far from one. The mean penalty is therefore about \(\beta\) times the reverse KL from the rollout policy to the learner, and about \(\beta/2\) times the variance of the IS weights, which is the quantity that makes untruncated IS unstable.

Use \(\tfrac12\ell^2\) and not \(-\ell\) or \(\rho-1-\ell\). It is nonnegative on every token, and its gradient does not contain \(\rho\), so the penalty cannot produce large weights of its own.

The penalty acts on the measured ratio. It therefore covers both sources of mismatch without telling them apart: weight lag (the engine sampled with older weights) and kernel mismatch (engine and trainer compute the same network with different GPU routines, so their probabilities differ even at identical weights).

There is no trust gate, token cap, or token mask. Every rollout and every valid policy token contributes both terms. The reference is the probability the engine recorded at sampling time, so no frozen reference model and no extra forward pass are involved. The penalty is a sampled-token estimate; a small value does not certify a full-vocabulary KL bound.

The per-token weight is \(A_{q,k}\rho-\beta\ell\), so \(\beta\) is measured against the advantage scale. \(\beta=10^{-3}\) was chosen for rewards in \([0,1]\) with group-centered, unwhitened advantages. Rescale it when the reward range changes.

Log the sampled-action Bernoulli KL as a diagnostic. With \(p=\mu_{q,k,c,t}\) and \(u=\pi_\theta(a_{q,k,c,t}\mid h_{q,k,c,t})\):

\[
d_{q,k,c,t}=p\log\frac{p}{u}+(1-p)\log\frac{1-p}{1-u},
\qquad
\bar D_{q,k}=
\frac{\sum_{c=1}^{C_{q,k}}\sum_{t=1}^{T_{q,k,c}}d_{q,k,c,t}}
{\sum_{c=1}^{C_{q,k}}T_{q,k,c}}.
\]

\(\bar D_{q,k}\) is not differentiated and rejects nothing. A batch mean of \(\bar D_{q,k}\) that keeps rising means the penalty is no longer holding the learner near its rollouts, and \(\beta\) is the knob to raise.

Gradient/loss reduction order, applied to the IS term and the penalty together:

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

For two traces containing 100 and 900 valid policy tokens, the trace-aware reduction gives each trace half of the rollout weight, rather than 10% and 90%. The penalty follows the same weights, so a rollout is penalized by a mean of squared log ratios and a long rollout is not penalized more in total than a short one.

## 4. Implementable loss and workflow

Let \(\operatorname{sg}\) denote stop-gradient. A loss implementing the estimator is

\[
\boxed{
\mathcal L=\frac{1}{Q}\sum_{q=1}^{Q}
\frac{1}{G_q}\sum_{k=1}^{G_q}
\frac{1}{C_{q,k}}\sum_{c=1}^{C_{q,k}}
\frac{1}{T_{q,k,c}}\sum_{t=1}^{T_{q,k,c}}
\Bigl[
-\operatorname{sg}(A_{q,k}\rho_{q,k,c,t})
\log\pi_\theta(a_{q,k,c,t}\mid h_{q,k,c,t})
+\frac{\beta}{2}\,\ell_{q,k,c,t}^{2}
\Bigr]
}
\]

Then \(\nabla_\theta\mathcal L=-\hat g\). In the IS term the advantage and the ratio are fixed weights and only the learner log probability is differentiated. The penalty is differentiated through \(\ell\). The IS term has the same gradient as \(-A\rho\), because \(\nabla_\theta\rho=\rho s\).

Conceptual PyTorch implementation, assuming all included traces are nonempty:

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
            log_rho = logp - trace.behavior_logp[valid]
            is_term = -advantage * log_rho.exp().detach() * logp
            penalty = 0.5 * beta * log_rho**2
            trace_losses.append((is_term + penalty).mean())  # token mean

        rollout_losses.append(torch.stack(trace_losses).mean())  # trace mean

    prompt_losses.append(torch.stack(rollout_losses).mean())  # rollout mean

loss = torch.stack(prompt_losses).mean()  # batch mean
loss.backward()
```

Workflow:

1. Sample \(G_q\) harness rollouts per prompt; store prompt and rollout identity, trace boundaries, valid-token masks, behavior log probabilities, and one outcome reward per rollout.
2. Recompute learner log probabilities on each trace's actual stored context.
3. Compute group-centered advantages and token log ratios.
4. Form the IS term and the penalty per token; apply token, trace, rollout, and batch means in that order.
5. Backpropagate and minimize the loss. Log the mean penalty and the mean \(\bar D_{q,k}\).

For distributed training or gradient accumulation, keep every prompt's group whole: compute its baseline over all \(G_q\) rollouts of that prompt, not over the subset that lands in one microbatch or trace pack. Preserve the same logical-batch weighting when aggregating gradients, especially with unequal microbatch sizes. Token packing must retain prompt/rollout/trace identities and nested reduction weights for both terms; a global mean over packed tokens does not implement this objective.

No critic, reward-standard-deviation normalization, PPO ratio clipping, trust gate, or Score Centering is included in this specification. The penalty pulls the learner toward the rollout policy on every step, including steps away from it that would have been safe, so early learning can be slower than with a gate; \(\beta\) sets that trade-off. Token IS remains a first-order correction and the nested length reduction intentionally alters sample weighting, so the estimator is not claimed to be an unbiased full on-policy gradient. Numerical clamps or extra masks, if added in production, should be documented as changes to this mathematical recipe.
