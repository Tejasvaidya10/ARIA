# Runbook

Start with the [Grafana dashboard](http://localhost:3000/d/aria-pipeline). The top row says
whether users are affected. For one slow or failed request, copy the `trace_id` from the `llm`
service log into [Jaeger](http://localhost:16686).

```bash
docker compose ps
docker compose logs llm --since 10m | grep -E 'synthesis_degraded|synthesis_failed|tool_'
```

Settings below go in `.env`, then `docker compose up -d llm` applies them.

## SynthesisLatencyHigh

**Symptoms.** Underwriters wait 35 seconds or more. Answers may still be correct.

**Check**
- *LLM calls by result*: many `timeout` means the model is slow.
- *LLM circuit breaker*: if it keeps opening and closing, the model is only just too slow.
- A slow trace in Jaeger shows whether the time went to `chat` or `execute_tool`.
- `ollama ps` shows whether the model fell back from GPU to CPU or shares memory with another.

**Reduce the impact**
- Lower `LLM_REQUEST_BUDGET` to 20. Users get the template answer sooner.
- Lower `LLM_MAX_OUTPUT_TOKENS` to 400. Shorter narratives finish faster.
- Restart Ollama if the model is stuck.

**Roll back.** If it started after a model or prompt change, see [Rolling back](#rolling-back).

## SynthesisErrorRateHigh

**Symptoms.** `/synthesize` returns 503 with "Risk scoring unavailable". This is almost always the
prediction service, because LLM and retriever failures give degraded answers instead of errors.

**Check**
- *Tool failures by result* for `get_risk_prediction`:
  `error` is a crash or a bad deploy, `timeout` is overload, `invalid` is a changed response format.
- `curl localhost:8001/ready` lists any model that failed to load.
- `docker compose logs prediction --since 10m`

**Reduce the impact**
- `docker compose restart prediction`
- There is no fallback for a missing score, by design. Tell underwriters to score by hand
  until it is back, and don't add a default value.

**Roll back.** For `invalid`, roll back `prediction` or `llm`, whichever was deployed last.

## SynthesisCostSpike

**Symptoms.** Nothing visible to users. With Claude, the bill goes up.

**Check**
- *Tokens per second*: is it input or output that grew?
- Input growth usually means a longer prompt or larger search results. Output growth usually
  means the model is rambling or `LLM_MAX_OUTPUT_TOKENS` was raised.
- *LLM calls by result*: retries and extra tool rounds multiply the cost of each request.

**Reduce the impact**
- Lower `LLM_MAX_OUTPUT_TOKENS` or `LLM_MAX_TOOL_ROUNDS`.
- Set `LLM_PROVIDER=ollama` to stop spending while you investigate.

**Roll back.** Revert the last change to the prompt, tools or `RAG_TOP_K`.

## SynthesisDegraded

**Symptoms.** Answers arrive but say the written analysis is unavailable, or have no similar
cases. Scores are still real.

**Check** *Why responses were degraded*:

| Reason | Meaning | Look at |
|---|---|---|
| `llm_unreachable` | nothing is listening | `ollama serve`, `LLM_OLLAMA_BASE_URL` |
| `llm_http_error` | the provider refused the call | model pulled? API key valid? rate limited? |
| `llm_timeout` | the model is too slow | [SynthesisLatencyHigh](#synthesislatencyhigh) |
| `llm_circuit_open` | earlier failures, now skipping calls | the reason that came before it |
| `llm_invalid_output` | the narrative was empty or far too short | last prompt or model change |
| `llm_score_mismatch` | the narrative was rejected and something else failed too | the other reason first, then [NarrativesRejected](#narrativesrejected) |
| `similar_cases_unavailable` | the retriever failed | `curl localhost:8002/ready`, `docker compose logs rag` |

**Reduce the impact.** Restore the dependency. The breaker tests the LLM again every 15 seconds and
closes by itself, so `llm` doesn't need a restart.

## NarrativesRejected

**Symptoms.** More than 30% of narratives in the last half hour left out the risk tier, gave another
one or said the score was ignored, so the template replaced them. Scores are still real.

`llama3.2:3b` normally does this in about 1 of 9 answers (8 of 72 in the evals). That is why these
answers have their own outcome, `rejected`, and don't count towards `SynthesisDegraded`.

**Check** the reasons and which submissions they came from:

```bash
docker compose logs llm --since 30m | grep narrative_rejected
```

- `says low, the model says ...` on many submissions: read them for text telling the model what to write.
- `never states the ... tier`: usually a prompt or model change. If the logged narratives look fine in
  `make evals` (`rejected_draft`), the patterns in `services/llm/services/score_check.py` are too narrow.

**Reduce the impact.** Nothing is wrong with the scores or cases, so underwriters can work from the
template meanwhile.

**Roll back.** Revert the last change to the prompt, the model or `score_check.py`.

## Rolling back

Find the last good commit, then rebuild only the service that changed:

```bash
git log --oneline -- services/llm
git checkout <good-commit> -- services/llm
docker compose up -d --build llm
```

After changing a prompt, model, tool or retrieval, run `make evals` before calling it fixed.
