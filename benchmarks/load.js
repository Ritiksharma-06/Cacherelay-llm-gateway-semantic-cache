import http from 'k6/http';
import exec from 'k6/execution';
import { Counter, Trend } from 'k6/metrics';

const config = JSON.parse(open(__ENV.PLAN));
const { urls, mode, rows, vus, seconds, rate, workload } = config;
const burst = ['burst', 'quota'].includes(workload);
const scenario = burst
    ? { executor: 'per-vu-iterations', vus, iterations: 1, maxDuration: '45s' }
    : { executor: 'constant-arrival-rate', rate, timeUnit: '1s', duration: seconds + 's',
        preAllocatedVUs: vus, maxVUs: vus };
export const options = {
    scenarios: { replay: scenario },
    summaryTrendStats: ['avg', 'med', 'p(95)', 'p(99)', 'max'],
    discardResponseBodies: true,
};
const cacheStatuses = ['MISS','BYPASS','COALESCED','EXACT_HIT','SEMANTIC_HIT'];
const outcomes = {};
for (const name of [...cacheStatuses,
    'expected429','unexpected','negativeHit','extra']) {
    outcomes[name] = new Counter(name);
}
const elapsed = new Trend('client_ms', true);
const exact = new Trend('hit_ms', true);
const diagnostics = {};
if (config.diagnose) {
    for (const code of ['auth_unavailable', 'limiter_unavailable', 'gateway_busy',
        'coordination_busy', 'provider_unavailable', 'other']) {
        diagnostics[code] = new Counter('error_' + code);
    }
}

export default function () {
    const i = exec.scenario.iterationInTest;
    if (!burst && i >= rate * seconds) {
        outcomes.extra.add(1);
        return;
    }
    const row = rows[i % rows.length];
    const data = row.payload;
    if (row.kind === 'unique') data.messages[0].content = 'Workspace document ' + i;
    const start = Date.now();
    const response = http.post(urls[i % urls.length] + '/v1/chat/completions',
        JSON.stringify(data), {
            timeout: '35s', redirects: 0, responseType: config.diagnose ? 'text' : 'none',
            headers: { Authorization: 'Bearer ' + __ENV.BENCH_KEY,
                'Content-Type': 'application/json', 'X-Cache-Mode': mode },
        });
    const ms = Date.now() - start;
    elapsed.add(ms);
    const status = response.headers['X-Cache-Status'];
    const requestId = response.headers['X-Request-Id'];
    if (response.status === 429 && workload === 'quota' && requestId &&
        /^[1-9][0-9]*$/.test(response.headers['Retry-After'])) {
        outcomes.expected429.add(1);
    } else if (response.status !== 200 || !cacheStatuses.includes(status) || !requestId) {
        outcomes.unexpected.add(1);
        if (config.diagnose) {
            let code;
            try { code = response.json('error.code'); } catch (_) { /* transport error */ }
            const bucket = Object.prototype.hasOwnProperty.call(diagnostics, code) ? code : 'other';
            diagnostics[bucket].add(1);
        }
    } else {
        outcomes[status].add(1);
        if (status === 'EXACT_HIT') exact.add(ms);
        if (row.kind === 'negative' && status === 'SEMANTIC_HIT') outcomes.negativeHit.add(1);
    }
}

export function handleSummary(data) {
    const result = { wall_ms: data.state.testRunDurationMs };
    for (const key of [...Object.keys(outcomes), ...Object.keys(diagnostics).map(k => 'error_' + k),
        'client_ms','hit_ms','http_reqs',
        'http_req_duration','dropped_iterations']) {
        result[key] = data.metrics[key] ? data.metrics[key].values : {count: 0};
    }
    return { stdout: JSON.stringify(result) };
}
