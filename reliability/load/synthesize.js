// Fixed, repeatable load against the LLM service.
//   VUS, DURATION   load shape (default 2 users for 60s)
//   RATE            requests per second; when set, load no longer waits for replies
//   TARGET          base URL of the LLM service
//   OUT             where to write the JSON summary
import http from "k6/http";
import { check } from "k6";
import { Counter, Rate, Trend } from "k6/metrics";

const target = __ENV.TARGET || "http://llm:8003";

const vus = Number(__ENV.VUS || 2);
const duration = __ENV.DURATION || "60s";
const rate = Number(__ENV.RATE || 0);

export const options = {
  scenarios: {
    steady: rate
      ? { executor: "constant-arrival-rate", rate, duration, preAllocatedVUs: 130 * rate, gracefulStop: "130s" }
      : { executor: "constant-vus", vus, duration, gracefulStop: "130s" },
  },
  summaryTrendStats: ["count", "min", "med", "avg", "p(95)", "p(99)", "max"],
};

const valid = new Rate("aria_valid");
const degraded = new Rate("aria_degraded");
const latency = new Trend("aria_latency_ms");
const statuses = new Counter("aria_status");

const TIERS = ["LOW", "MODERATE", "HIGH", "CRITICAL"];

// Synthetic submissions only. No real applicant data.
const SUBMISSIONS = [
  { PERIL: ["fire", "smoke"], MONEY: ["$75,000", "$500,000"], COVERAGE_TYPE: ["commercial property"], PROPERTY_TYPE: ["wood-frame office"] },
  { PERIL: ["flood"], MONEY: ["$20,000", "$250,000"], COVERAGE_TYPE: ["homeowners"], PROPERTY_TYPE: ["residential"] },
  { PERIL: ["collision"], MONEY: ["$12,500"], COVERAGE_TYPE: ["auto"] },
  { PERIL: ["theft"], MONEY: ["$8,000", "$60,000"], COVERAGE_TYPE: ["inland marine"] },
  { PERIL: ["wind", "hail"], MONEY: ["$140,000", "$1,200,000"], COVERAGE_TYPE: ["commercial property"], PROPERTY_TYPE: ["warehouse"] },
];

function parse(res) {
  try {
    return res.json();
  } catch (_) {
    return null;
  }
}

export default function () {
  const i = (__VU * 7 + __ITER) % SUBMISSIONS.length;
  const res = http.post(
    `${target}/synthesize`,
    JSON.stringify({ submission_id: `load-${__VU}-${__ITER}`, entity_summary: SUBMISSIONS[i] }),
    { headers: { "Content-Type": "application/json" }, timeout: "125s" },
  );
  const body = parse(res);
  const ok =
    res.status === 200 &&
    body !== null &&
    TIERS.includes(body.risk_tier) &&
    typeof body.underwriter_narrative === "string" &&
    body.underwriter_narrative.length > 0;

  check(res, { "valid analysis": () => ok });
  valid.add(ok);
  degraded.add(ok && body.degraded === true);
  // An answer that lost its score or its cases but doesn't say so.
  const unflagged =
    ok && !body.degraded && (body.key_risk_factors.length === 0 || body.similar_cases.length === 0);
  latency.add(res.timings.duration, {
    ok: String(ok),
    degraded: String(ok && body.degraded === true),
    unflagged: String(unflagged),
    status: String(res.status),
  });
  statuses.add(1, { status: String(res.status) });
}

export function handleSummary(data) {
  const m = data.metrics;
  const value = (name, key) => (m[name] ? m[name].values[key] : null);
  const round = (n) => (n === null || n === undefined ? null : Math.round(n));
  const summary = {
    label: __ENV.LABEL || "run",
    load: rate ? `${rate} requests/s` : `${vus} users`,
    duration,
    requests: value("aria_latency_ms", "count"),
    valid_rate: value("aria_valid", "rate"),
    degraded_rate: value("aria_degraded", "rate"),
    latency_ms: {
      p50: round(value("aria_latency_ms", "med")),
      p95: round(value("aria_latency_ms", "p(95)")),
      p99: round(value("aria_latency_ms", "p(99)")),
      max: round(value("aria_latency_ms", "max")),
    },
  };
  const out = { stdout: JSON.stringify(summary, null, 2) + "\n" };
  if (__ENV.OUT) out[__ENV.OUT] = JSON.stringify(summary, null, 2) + "\n";
  return out;
}
