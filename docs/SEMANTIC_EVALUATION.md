# Static FAQ evaluation v1

**Reverified on 23 December 2026.** The [release review](PHASE6_REVIEW.md)
repeated the offline gate and Redis replay. The measured point estimates meet NFR-04
for the closed `workspace-faq-v1` demo. Keep it off by default. A deployment
must select this snapshot, the tenant must approve the workload and the
caller must opt in. General chat has no semantic approval.

## Data and ground truth

[Authoring source](../benchmarks/dataset.py) · [1,120 pairs](../benchmarks/faq_v1.csv) ·
[Full sweep, environment and all errors](../benchmarks/faq_v1.json)

These are synthetic English documentation questions for a fictional workspace
product. The coding assistant authored 32 areas with two contrasting procedures
and a synonym phrase per procedure. No customer prompts, human annotations,
vendor responses or model scores supplied labels. The authoring rule asks whether
the same documentation procedure with the same constraints can be reused.

- Four phrasings per procedure give six positive unordered pairs. The 16
  cross-procedure combinations per area are hard negatives, e.g. starting
  versus stopping a backup.
- Seven additional pairs per area change just polarity, role, version,
  product name, quantity, unit or fictional demo persona. All are mandatory
  negatives, even when an actual product might answer both questions alike.
- In total there are 384 positive and 736 negative pairs, including 224
  mandatory negatives. Each half has 16 disjoint areas, 192 positives, 368
  negatives and 112 mandatory fixtures. The split precedes scoring. Generic
  sentence frames repeat across areas. The 704 approved strings are packaged
  without labels or intent IDs in [the catalog](../app/cache/faq_v1.txt).
- The review found 352 distinct strings per split, no shared question or
  area across splits, and no repeated unordered pair. The evaluator now
  rejects input that differs from the authored rows or violates these
  boundaries. The generic wording and guard vocabulary are shared. The
  catalog was known before evaluation, so this does not measure behavior
  on unseen free-form queries.
- Assumed synonyms may depend on the product. Repeated strings and shared
  templates make examples correlated. No independent reviewer adjudicated
  equivalence. This measures reuse decisions, not answer correctness. The
  fake provider returns a digest and has no product knowledge.

## Protocol and results

Each pair has one seeded entry and a different query in the same family.
Apply normalized float32 cosine and the serving guards. Sweep 0.50 to 1.00
in 0.01 steps on tuning data alone. Require at least one hit, precision
at least 0.99 and zero mandatory accepts. Maximize recall, preferring the
higher threshold on ties. Freeze the threshold before embedding held-out
questions. Use the same gate on held-out data. Count correct accepts over
all accepts for precision and over all positives for recall.

| Split | Threshold | Correct / accepted | Precision | Recall | False accepts / hard negatives | Mandatory accepts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Tune | 0.90 | 73 / 76 | 96.05% | 38.02% | 3 / 368 | 0 / 112 |
| Tune | 0.93 | 52 / 53 | 98.11% | 27.08% | 1 / 368 | 0 / 112 |
| Tune | **0.94** | 37 / 37 | 100% | 19.27% | 0 / 368 | 0 / 112 |
| Tune | 0.95 | 14 / 14 | 100% | 7.29% | 0 / 368 | 0 / 112 |
| Held out | **0.94** | **43 / 43** | **100%** | **22.40%** | **0 / 368** | **0 / 112** |

All 149 held-out mistakes were missed paraphrases. For example, “How do I
start a backup?” scored 0.9366 against “What are the steps to start a
backup?” and 0.9114 against “Could you explain how to begin a backup?”.
A miss spends a provider call. The precision sample is small. Even under
independence a two-sided 95% Wilson interval for 43/43 is roughly 91.8–100%.
The data cannot establish a 99% population lower bound.

After scoring, the evaluator checks the remaining 246,336 unordered catalog
combinations for unlabelled hits. It found zero. This is an audit only,
with no additional labels or tuning. Any such hit requires review before
release. A second calculation using float64 NumPy dot products on the
normalized float32 output, with the serving guard signatures, reproduced
all 51 tuning points, the selected threshold, all 149 errors and zero
unlabelled accepts. This cross-check uses the same labels and weights.
A separate real Redis replay agreed on all 560 held-out decisions.
Each pair used a fresh API key scope and the real exact/lease/FLAT path.
It does not test ranking among many competing eligible seeds.

## Resource and latency observations

Measured on Windows 11 x64, AMD64 Family 23 Model 104, Python 3.12.10,
Torch 2.10.0 and Transformers 4.57.6. MiniLM uses one local CPU worker,
one Torch intra-op thread, mean pooling and L2 normalization. Weights occupy
90,868,376 bytes on disk. Each raw vector is 1,536 bytes, excluding hash,
index, exact record, allocator and model runtime overhead. No external
embedding API or paid generation was used. CPU, RAM and power costs remain
unpriced. The offline evaluator embeds each distinct string once.

| Serial local observation | n | p50 ms | p95 ms | p99 ms |
| --- | ---: | ---: | ---: | ---: |
| CPU embedding on 19 December including executor handoff, excluding model load | 704 | 14.87 | 27.38 | 41.93 |
| Held-out query on 19 December under coverage through single-flight, Redis on loopback, zero-delay fake on misses | 560 | 40.05 | 54.80 | 64.55 |

The second row is a separate functional replay. It excludes seeding, HTTP,
authentication and rate limiting. Offline percentiles use nearest rank.
Replay uses inclusive interpolation. No sustained load or cost savings claim.

## Reproduce on a Python 3.12 host

Install the existing development lock, then the optional CPU dependencies.
The local run used the cached snapshot. To fetch it in a fresh environment,
use the pinned revision below. Only three files are needed. The adapter
verifies their SHA-256 digests before loading. Model weights stay outside Git.

```powershell
python -m pip install -r requirements-dev.lock
python -m pip install -r requirements-semantic.lock
$env:FAQ_EVAL_MODEL = python -c "from huggingface_hub import snapshot_download; print(snapshot_download('sentence-transformers/all-MiniLM-L6-v2', revision='1110a243fdf4706b3f48f1d95db1a4f5529b4d41', allow_patterns=['config.json','model.safetensors','tokenizer.json']))"
$env:HF_HUB_OFFLINE = '1'
python -m benchmarks.dataset
python -m benchmarks.evaluate "$env:FAQ_EVAL_MODEL"
docker compose up -d --wait postgres redis
python -m pytest -q -s -m integration tests/integration/test_semantic.py -k real_held_out --tb=short
```

The generator rewrites the CSV and catalog deterministically. The evaluator
rewrites the JSON, including machine-dependent timings. Replay compares each
decision with that artifact and checks actual seed storage and rejection counts.
The release digest in `app/cache/semantic.py` covers the current workload,
model, threshold, sorted catalog and its guard signatures along with the
report's workload, model, dataset digest, tuning sweep, held-out metrics,
gate result and unlabelled hits. Timings can vary. The host needs the report
at startup. A failed or missing report disables the optional adapter. Restart
replicas to apply changes. Existing exact records retain their TTL and the
new release uses a distinct semantic family.
Changing the input or guard policy requires fresh calibration and independent
held-out review, a workload version bump and a new approved release. Leave
the adapter unconfigured on failure. Do not optimize against this held-out set.
