# GitHub presentation and release draft

## Repository metadata

**Description**

> Multi-tenant LLM gateway with Redis exact and semantic caching, distributed request coalescing, bounded provider failover, and reproducible k6 evidence.

**Topics**

`llm-gateway` · `semantic-cache` · `distributed-systems` · `singleflight` · `rate-limiting` · `fastapi` · `redis` · `postgresql` · `observability` · `k6` · `docker-compose` · `system-design`

**Manual setup**

1. Edit the repository's **About** section to set the description and topics. Verify the branch's **CI** workflow and that the badge resolves for the intended audience. [Topics](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/classifying-your-repository-with-topics) · [Actions badge](https://docs.github.com/en/actions/how-tos/monitor-workflows/add-a-status-badge)
2. Under **Settings → Social preview**, upload the [1280 × 640 PNG](assets/portfolio/social-preview.png). Preview the repository card after the update. [GitHub social preview](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/customizing-your-repositorys-social-media-preview)
3. After the approved static deployment passes trusted HTTPS, direct route, refresh and offline-network checks, set **Website** to the verified public root and add the verified `/architecture` URL beside the README's local preview. The public URL is still pending. [Pages verification](DEPLOYMENT.md#verify-and-roll-back)
4. Preview the README on the repository branch when available. Confirm the badge, all Mermaid diagrams, both linked GIFs and relative links. Keep this release draft untagged until the exact candidate and publication have been approved. [Repository release gates](RELEASE_CHECKLIST.md)

## Media

| Media | Provenance |
| --- | --- |
| [README banner](assets/portfolio/banner.svg) and [social preview](assets/portfolio/social-preview.png) | Original composition using CacheRelay's layered relay icon and blue palette. The social image includes the actual Architecture Explorer map. |
| [Architecture screenshot](assets/portfolio/architecture.png) and [GIF](assets/portfolio/architecture.gif) | Local Chrome capture of the current public build stepping through the conceptual exact-miss scenario. |
| [Request Inspector screenshot](assets/portfolio/inspector.png) and [GIF](assets/portfolio/exact-replay.gif) | Connected Vite console against an isolated loopback stack. A disposable admin ran the built-in exact replay and verified accounting. |
| [Benchmark Explorer screenshot](assets/portfolio/benchmarks.png) | Local public build showing the historical Phase 6 evidence interface. |

The README uses static screenshot links so readers can choose when to play the GIFs. The [documentation index](INDEX.md) is the starting point for source-level diagrams, reports and runbooks.

## Reference presentation review

The reference puts a hosted demo and short explanation before the pipeline. Its README serves as a technical tour with direct code pointers, then links to deployment material and gives readers a credential-free simulator. The visual demo and explicit simulation disclosure make it easy to understand what a visitor is seeing. CacheRelay uses the same general presentation priorities in its own structure, with local captures up front, separate test and release evidence, and a case study organized around concurrency, isolation and observed failures. [Reference repository](https://github.com/ChethanKMurthy/llm-gateway)

## Draft release notes

### CacheRelay — local portfolio and static showcase candidate

- Added a source-linked system tour, documented API replay and real Chrome captures of the local console and conceptual Architecture Explorer.
- The gateway supports tenant-scoped exact reuse, optional approved FAQ retrieval, shared Redis leases, atomic quota admission, bounded provider routing and asynchronous request accounting.
- Three local HTTPS 100-client cold bursts each served 100 requests with one generation. Two of three direct runs delivered 30,000 warm exact hits at 100 RPS with 27–28 ms hit p95.
- All final local HTTPS sustained trials missed the latency and delivery targets. Full current integration qualification remains open following intermittent coordination failures. The optional encoder remains outside release images pending dependency qualification.
- The public frontend is a locally verified static artifact. Hosted publication and edge verification are pending. The live backend awaits repeatable capacity, exact-revision CI, trusted staging and rollback evidence.

[Performance and faults](PHASE7A6_3_VERIFICATION.md) · [Deployment status](DEPLOYMENT_STATUS.md) · [Local startup](LOCAL_DEVELOPMENT.md)
