import http from 'k6/http';
import { check } from 'k6';
import { Trend, Counter } from 'k6/metrics';
import { SharedArray } from 'k6/data';
import exec from 'k6/execution';
const sessions = new SharedArray('sessions', () => JSON.parse(open('/fixtures/perf-sessions.json')).sessions);
const cookieName = 'sessionid';
const base = __ENV.BASE_URL || 'http://127.0.0.1';
const rate = Number(__ENV.RATE || 1000);
const duration = __ENV.DURATION || '30s';
const apiOnly = __ENV.WORKLOAD === 'api';
const apiMixed = __ENV.WORKLOAD === 'api_mixed';
const writeMix = __ENV.WORKLOAD === 'write';
const submissions = new Counter('claim_submissions');
const dynamicOnly = __ENV.WORKLOAD === 'dynamic' || apiOnly || writeMix;
const routeMetrics = Object.fromEntries(['landing','dashboard','policies','billing','policy_detail','documents','invoice_detail','static','api_summary','api_policies','api_invoices','api_claims','claim_submit'].map(n=>[n,new Trend('route_'+n,true)]));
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
  const session = sessions[(i + Math.floor(i / 100)) % sessions.length];
  let path, marker, route, kind = 'dynamic', cookie = true;
  if (writeMix && i % 10 === 0) {
    const slot = Math.floor(i / 10);
    const owner = sessions[slot % sessions.length];
    const path = owner.claims[Math.floor(slot / sessions.length)];
    if (!path) { check(null, {'write fixture available': () => false}); return; }
    http.cookieJar().clear(base);
    const res = http.post(base + path, {submit:'1'}, {redirects:0,timeout:'5s',
        tags:{kind:'dynamic',name:'claim_submit'}, cookies:{[cookieName]:owner.cookie,csrftoken:owner.csrf},
        headers:{'X-CSRFToken':owner.csrf}});
    routeMetrics.claim_submit.add(res.timings.duration);
    const ok = check(res, {'claim redirect': r => r.status === 302 && r.headers.Location === path});
    if (ok) submissions.add(1);
    return;
  }
  if (apiMixed && bucket < 60) {
    path = '/static/css/workspace.css'; marker = '.document-row'; route = 'static'; kind = 'static'; cookie = false;
  } else if (apiOnly || apiMixed) {
    const pick = apiOnly ? bucket : (bucket - 60) * 2.5;
    const resource = pick < 25 ? 'summary' : pick < 50 ? 'policies' : pick < 75 ? 'invoices' : 'claims';
    path = '/api/v1/customer/'+resource+'/'; marker = '"resource": "'+resource+'"'; route = 'api_'+resource;
  } else {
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
  }
  if (!route) route = kind === 'static' ? 'static' : path === '/' ? 'landing' : path === '/customer/' ? 'dashboard' : path === '/policies/' ? 'policies' : path === '/billing/' ? 'billing' : path === '/documents/' ? 'documents' : path.startsWith('/policies/') ? 'policy_detail' : 'invoice_detail';
  const params = { redirects: 0, timeout: '5s', tags: {kind, name: kind === 'static' ? 'static' : path.replace(/\d+/g, ':id')}, headers: {} };
  // A VU can reuse a different customer's session on every request. No persistent cookies.
  http.cookieJar().clear(base);
  if (cookie) params.cookies = {[cookieName]: session.cookie};
  const res = http.get(base + path, params);
  routeMetrics[route].add(res.timings.duration);
  check(res, {'expected status and content': r => r.status === 200 && r.body && r.body.includes(marker)});
}
export function handleSummary(data) {
  const m = data.metrics;
  const summary = {
    workload: writeMix ? 'write' : apiMixed ? 'api_mixed' : apiOnly ? 'api' : dynamicOnly ? 'dynamic' : 'mixed', target_rps: rate, duration,
    completed_rps: m.http_reqs?.values?.rate,
    requests: m.http_reqs?.values?.count,
    p95_ms: m.http_req_duration?.values?.['p(95)'],
    dynamic_p95_ms: m['http_req_duration{kind:dynamic}']?.values?.['p(95)'],
    error_rate: m.http_req_failed?.values?.rate,
    check_rate: m.checks?.values?.rate,
    dropped: m.dropped_iterations?.values?.count || 0,
    claim_submissions: m.claim_submissions?.values?.count || 0,
    routes_p95_ms: Object.fromEntries(Object.entries(m).filter(([k])=>k.startsWith('route_')).map(([k,v])=>[k,v.values?.['p(95)']])),
    thresholds: Object.fromEntries(Object.entries(m).filter(([_,v]) => v.thresholds).map(([k,v])=>[k,v.thresholds])),
  };
  return {'stdout': 'PERF_RESULT '+JSON.stringify(summary)+'\n', '/results/summary.json': JSON.stringify(summary,null,2)};
}
