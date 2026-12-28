# Replaying the v1 experiments

Use Python 3.12, Docker Desktop with Linux containers and k6 **1.2.3** on the host.
Install the corresponding [Grafana release](https://github.com/grafana/k6/releases/tag/v1.2.3)
and check its archive against the release checksums. Use the project venv and
run from the repository root. The only extra benchmark dependency is psutil
for sampling host Uvicorn processes. No vendor key is needed.

## Start isolated dependencies

In a fresh PowerShell session, use a project name and ports reserved for
these tests. Confirm the ports are unused and the project is yours before
initializing it. Do not point these tests at production. Keep the ordinary
development stack on its own ports and volumes.

```powershell
python -m pip install -r requirements-dev.lock
python -m pip install psutil==7.1.3
k6 version
$env:COMPOSE_PROJECT_NAME = 'cacherelaybench6'
$env:POSTGRES_PORT = '25432'
$env:REDIS_PORT = '26379'
$env:CACHERELAY_TEST_ISOLATED = '1'
docker compose up -d --wait postgres redis
$env:DATABASE_URL = 'postgresql+asyncpg://cacherelay:local-only@127.0.0.1:25432/cacherelay_test'
$env:REDIS_URL = 'redis://127.0.0.1:26379/0'
python -m alembic upgrade head
python -m alembic check
```

The test fixture switches to these loopback ports with
`CACHERELAY_TEST_ISOLATED=1`. The load harness always uses those addresses,
the test database and host ports 28101 and 28102. Each active replica runs
in its own process. Keep this stack idle during comparisons.

## Quality gate

Follow the model installation section of the [evaluation](../docs/SEMANTIC_EVALUATION.md)
through the offline setting. The following commands leave the reviewed JSON intact.

```powershell
$evaluation = Join-Path $env:TEMP "faq-$([guid]::NewGuid()).json"
python -m benchmarks.evaluate "$env:FAQ_EVAL_MODEL" --output $evaluation
python -c "import sys; from pathlib import Path; from app.cache.semantic import approved_release; sys.exit(0 if approved_release(Path(sys.argv[1])) else 1)" $evaluation
if ($LASTEXITCODE) { throw 'Keep D disabled' }
python -m pytest -q -s -m integration tests/integration/test_semantic.py -k real_held_out
```

Only include D after a successful evaluation and replay. D refuses to start
without the reviewed report, verified local weights and working Redis index.
A, B and C need no embedding installation. The default variant list omits D.

## Run, resume and reset

```powershell
$out = 'benchmarks/results/local'
foreach ($rep in 1,2,3) {
    foreach ($n in 1,2) {
        python -m benchmarks.run --output $out --variants C --workloads exact --rate 100 --seconds 300 --warm --replicas $n --repeat $rep
        if ($LASTEXITCODE) { throw 'Sustained run failed' }
    }
}
python -m benchmarks.run --output $out --variants A B C D --replicas 1 --suite
python -m benchmarks.run --output $out --variants D C B A --replicas 2 --suite
python -m benchmarks.run --output $out --variants A B C D --workloads burst --vus 100 --latency 500 --repeat 3
python -m benchmarks.run --output $out --variants C --workloads unique --vus 96 --rate 400 --seconds 5 --repeat 1
python -m benchmarks.report $out
python -m benchmarks.verify $out --strict-accounting
```

For a separate diagnostic reproduction, run
`python -m benchmarks.run --output benchmarks/results/local/diagnostic --variants A --workloads burst --vus 100 --latency 500 --repeat 5 --diagnose`.
This enables response parsing with an allowlist of error codes. It never
stores response bodies. Keep diagnostic timings separate from normal runs.
To repeat only the quota check, run
`python -m benchmarks.run --output benchmarks/results/local/recheck --variants C --workloads quota --vus 12 --repeat 1`.

Run one command at a time. Inspect exit codes. Every completed repetition
has a separate JSON checkpoint written via atomic rename. Rerun the same
command to skip completed cases, including measured failures. Use a new
output directory for changed code, dependencies, hardware, pricing or a fresh
campaign. The runner checks SHA-256 over application Python, dependency
locks and the measurement scripts, plus a digest of the ordered seeds and
request templates. k6 appends the iteration number to unique messages.
The filenames also bind the scenario and repetition. Installed versions,
machine load and Docker settings still need independent checks. Legacy
directories such as `v1` support reporting only. Regenerate `runs.csv` and `summary.md`
at any time. Raw records contain no credentials, tenant IDs or bodies.
Keep binary profiler dumps outside Git.

A fresh random tenant and key reset cache visibility and quota on each run.
No flush, table truncation or shared key deletion occurs. Exact and vector
entries expire in 540–600 seconds. Index size, epoch keys, test identities and
accounting history accumulate. This is a logical cold start, not an empty
database. To stop while retaining the test volume, run
`docker compose -p cacherelaybench6 stop` in the same shell. For a fresh
volume use a new project name with the test ports freed.

## Workload semantics

[trace.py](trace.py) fixes seed 61223 and validates the labeled source.
Each 100-row mixed trace includes 25 exact repeats, 35 distinct catalog
paraphrases and 40 first-seen queries. Cold traffic inserts 12 anchors at
the front, counting them among the 40. Warm traffic sends the 12 anchors
serially before the timed window and includes 40 unique synthetic IDs in it.
The other traces use ten exact anchors, unique IDs only, 25 anchors with
75 alternate phrasings, or mandatory negative pairs. Refer to `Row.anchor`
and `kind` for expected equivalence. The trace defines offered order.
Completion and cache publication can race.

The suite uses 20 arrivals/s for five seconds and 32 fixed VUs. It runs
three repetitions of each main mixed comparison, plus individual diagnostic
traces. The two-replica suite adds 100 seeded mandatory negatives and a
separate C quota check. Custom runs accept `--workloads`, `--warm`,
`--replicas`, `--rate`, `--seconds`, `--latency` in ms, `--vus` and
`--repeat`. Longer runs cycle the catalog, so paraphrases can become exact
hits on later passes. Unique IDs keep increasing. Use exactly 100 arrivals
for the specified mixed split. Burst and quota use one iteration per VU.
Their rate and duration fields are inactive. The sustained run cycles only
the prewarmed exact catalog. An offered rate can exceed achieved throughput.
k6 can schedule one extra boundary iteration, capped in the script.

The runner sends the same model and body across variants. Only the cache
header and server strategy change. Keys have a shared 60,000 RPM tenant and
key policy with burst 1,000 except the 1 RPM, burst 2 quota case. Every call
authenticates and consumes admission before lookup. The warm-up uses the
selected mode even for A. Before starting k6, the runner verifies request,
generation and persisted counts, exact stores for B/C/D and successful
embeddings plus vector stores for D. It excludes seed work from timed
deltas. The fake delay is a constant distribution. Host CPU scheduling,
connection setup, TTL jitter and follower backoff remain variable.

## Failure and profiling commands

```powershell
# Includes a real pre-invalidation RDB reload with Search on a second Redis process.
python -m benchmarks.faults
$tmp = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
python -m pytest -q -m "integration or not integration" --basetemp=$tmp -p no:cacheprovider
$profile = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
python -m benchmarks.run --output $profile --variants C --replicas 1 --workloads exact --warm --seconds 8 --rate 35 --repeat 1 --profile
python -c "import pstats,sys; pstats.Stats(sys.argv[1]).strip_dirs().sort_stats('cumulative').print_stats(45)" "$profile/C-0.prof"
```

The fault script starts a temporary disposable Redis container with two
Docker-assigned loopback ports and no host mounts. Only that container is paused or put under
memory pressure. Run without Python optimization so assertions are enabled.
Profiler runs include startup, a small warm-up and shutdown. Timing under
instrumentation is diagnostic only. See the [report](../docs/BENCHMARKS.md)
for results and omissions.

## Optional real-provider check

Use the [Ollama setup](../docs/LOCAL_DEVELOPMENT.md#providers-and-metrics) on a separate
ordinary stack with a trusted model tag. Provision with `--allow-ollama`.
Send one example chat to `ollama-chat` with `X-Cache-Mode: off`, check
`X-Provider`, returned model and usage history. Keep any real measurements
separate. Do not put a real key into k6 or extrapolate the synthetic prices.


## Verifying the final hardening measurements

Run `python -m benchmarks.verify benchmarks/results/hardened --strict-accounting`
from the release tree. It recalculates the measurement source digest, each
ordered replay digest, the configuration filename, warmup counts and HTTP
totals. Strict mode also rejects incomplete request and generation accounting.
Check errors, arrival drops and latency separately. This is a consistency
check. The hashes do not authenticate the raw measurements or cover Docker,
test files, machine state or installed packages.

For each of `prehardening` and `instrumented`, make a **separate disposable
copy** of the release sources (include `app/cache/faq_v1.txt`), locks,
benchmarks and results. Use LF line endings for Python files and exclude
credentials and virtual environments. From that copy only, apply
`git apply --unidiff-zero benchmarks/results/prehardening/from-hardened.patch`
or its instrumented counterpart. Use the same Python environment and run
`python -m benchmarks.verify benchmarks/results/prehardening` or the
corresponding instrumented command. Each deliberately records a failure
of the healthy accounting criterion. Neither patch is an upgrade. To
repeat these runs use a fresh output directory with C, one replica,
warm exact, 100/s, 32 VUs, one repetition and 300 or 30 seconds respectively.
Compare distributions and reconciliation, without expecting identical
wall time, CPU load or absolute counts. The standalone pre-hardening
profile uses the same reconstructed baseline with `--seconds 15 --profile`.
The quality report keeps the approved gate fields and omits per-pair text.
