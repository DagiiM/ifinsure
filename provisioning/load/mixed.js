import http from 'k6/http';
import { check } from 'k6';
import { SharedArray } from 'k6/data';
import exec from 'k6/execution';
const fixture = JSON.parse(open('/fixtures/perf-sessions.json'));
const sessions = new SharedArray('sessions', () => fixture.sessions);
const base = __ENV.BASE_URL || 'http://127.0.0.1';
const rate = Number(__ENV.RATE || 1000);
const duration = __ENV.DURATION || '30s';
const dynamicOnly = __ENV.WORKLOAD === 'dynamic';
export const options = {
  discardResponseBodies: false,
  scenarios: { mixed: { executor: 'constant-arrival-rate', rate, timeUnit: '1s',
    duration, preAllocatedVUs: Math.min(200, rate), maxVUs: Math.min(600, rate * 2), gracefulStop: '5s' } },
  thresholds: {
    http_req_failed: ['rate<0.001'],
    checks: ['rate>0.999'],
    http_req_duration: ['p(95)<200'],
    'http_req_duration{kind:dynamic}': ['p(95)<200'],
    dropped_iterations: ['count==0'],
  },
};
export default function () {
  const i = exec.scenario.iterationInTest;
  const bucket = i % 100;
  const session = sessions[i % sessions.length];
  let path, marker, kind = 'dynamic', cookie = true;
  if (!dynamicOnly && bucket < 60) { path = '/static/css/workspace.css'; marker = '.document-row'; kind = 'static'; cookie = false; }
  else {
    const pick = dynamicOnly ? bucket : (bucket - 60) * 2.5;
    if (pick < 10) { path = '/'; marker = 'ifinsure'; cookie = false; }
    else if (pick < 35) { path = '/customer/'; marker = 'Dashboard'; }
    else if (pick < 55) { path = '/policies/'; marker = 'Policies'; }
    else if (pick < 70) { path = '/billing/'; marker = 'Invoices'; }
    else if (pick < 80) { path = session.policy; marker = 'BENCH-'; }
    else if (pick < 90) { path = '/documents/'; marker = 'Documents'; }
    else { path = session.invoice; marker = 'BENCH-'; }
  }
  const params = { redirects: 0, timeout: '5s', tags: {kind, name: kind === 'static' ? 'static' : path.replace(/\d+/g, ':id')}, headers: {} };
  // A VU can reuse a different customer's session on every request. No persistent cookies.
  http.cookieJar().clear(base);
  if (cookie) params.cookies = {[fixture.cookie_name]: session.cookie};
  const res = http.get(base + path, params);
  check(res, {'expected status and content': r => r.status === 200 && r.body && r.body.includes(marker)});
}
export function handleSummary(data) {
  const m = data.metrics;
  const summary = {
    workload: dynamicOnly ? 'dynamic' : 'mixed', target_rps: rate, duration,
    completed_rps: m.http_reqs?.values?.rate,
    requests: m.http_reqs?.values?.count,
    p95_ms: m.http_req_duration?.values?.['p(95)'],
    dynamic_p95_ms: m['http_req_duration{kind:dynamic}']?.values?.['p(95)'],
    error_rate: m.http_req_failed?.values?.rate,
    check_rate: m.checks?.values?.rate,
    dropped: m.dropped_iterations?.values?.count || 0,
    thresholds: Object.fromEntries(Object.entries(m).filter(([_,v]) => v.thresholds).map(([k,v])=>[k,v.thresholds])),
  };
  return {'stdout': 'PERF_RESULT '+JSON.stringify(summary)+'\n', '/results/summary.json': JSON.stringify(summary,null,2)};
}
