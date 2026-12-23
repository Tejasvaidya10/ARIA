# Postmortem 01: every request failed while the LLM was down

This was a planned failure test on 2026-12-23, not a production incident. No real users or
applicant data were involved. The numbers come from `reliability/results/drill-off.json` (the code
before the guardrails) and `drill-on.json` (after).

## Summary

With the LLM stopped for 90 seconds, the original code failed all 91 requests sent to it. The risk
model and the retriever were healthy the whole time, and their results had already been fetched for
each request. ARIA threw them away because it couldn't write the paragraph on top.

## Impact

- 91 of 91 requests returned a 500 during the outage.
- Underwriters would have lost the risk score, factors and similar cases, none of which need an LLM.

## Timeline

Seconds from the start of the fault, at one request per second.

| Time | Event |
|---|---|
| 0 s | The LLM's port is closed. Requests start failing straight away |
| 59 s | `SynthesisErrorRateHigh` fires |
| 90 s | The LLM is started again |
| 93 s | First complete answer |

The alert rules were written for this project. The original code had metrics but no alerts, so
nobody would have been told.

## Cause

`OllamaProvider` turned any connection error into a `SynthesisError`, and the route turned that into
a 500. The LLM was treated as required, although only the narrative depends on it.

## What made it worse

- The Grafana error panel filtered a metric by `status_code`, a label that metric doesn't have. It
  could never show an error, in this outage or any other.
- When the *risk model* failed, the code did the opposite and returned a default score of 0.5
  with nothing in the API response to say it was a default. That is worse than an error.

## Fixes

| Fix | Status |
|---|---|
| Template narrative from the risk score, marked `degraded: true` | Done |
| Circuit breaker, so a dead LLM isn't called on every request | Done |
| No default score. A missing score is a 503 | Done |
| Error panel uses a metric that records the status | Done |
| `SynthesisDegraded` alert, because the fallback keeps the error rate at zero | Done |
| Show the degraded state in the React dashboard | Open |

## The same outage after the fixes

All 90 requests got a valid answer with the real score and similar cases, each marked degraded. The
breaker opened, `SynthesisDegraded` fired after 44 seconds, and the first complete answer came 6
seconds after the LLM returned.

## Lesson

A fallback changes what the alerts have to watch. In the first run with guardrails on, the error
rate stayed at zero and no alert fired during a total LLM outage. The degraded alert was added
because of that run.
