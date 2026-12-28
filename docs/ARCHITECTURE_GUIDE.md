# Architecture guide

Start with the [system overview](../README.MD#architecture). The diagrams below follow the current implementation and link to the corresponding code. The [full architecture](Architecture.md) documents API and storage contracts.

## Request lifecycle

```mermaid
flowchart TD
    A["Bound request body and deadline"] --> B["Validate schema and authenticate"]
    B --> C["Resolve alias and reuse permissions"]
    C --> D{"Tenant and key quota admitted?"}
    D -->|No| E["429 or dependency error"]
    D -->|Yes| F{"Deterministic cache opt-in?"}
    F -->|No| G["Route request · BYPASS"]
    F -->|Yes| H{"Exact / eligible FAQ hit?"}
    H -->|Yes| I["Wrap cached result with fresh metadata"]
    H -->|No| J["Lease election or bounded cache-outage recovery"]
    J -->|"Validated winner"| I
    J -->|"Owner or permitted bypass"| K["Route within remaining budget"]
    K --> L["Publish eligible primary result if fenced"]
    G --> M["Return response or mapped error"]
    I --> M
    L --> M
    M -.-> N["Account for request and actual attempts · emit telemetry"]
```

Auth, policy and input validation can reject before admission. Coordination can return a bounded error from the election path. Usage capture is a side effect of request handling. [HTTP boundary](../app/api/gateway.py) · [Gateway orchestration](../app/gateway/service.py) · [Redis admission](../app/coordination/limiter.py)

## Distributed single-flight

```mermaid
sequenceDiagram
    participant A as Gateway A
    participant R as Shared Redis
    participant B as Gateway B
    participant P as Provider
    A->>R: SET lease token A NX PX
    R-->>A: Owner
    B->>R: SET lease token B NX PX
    R-->>B: Contended
    A->>R: Recheck exact response under lease
    A->>P: Generate on eligible miss
    loop Jittered polls within deadline
        B->>R: Read validated result and lease state
    end
    P-->>A: Complete primary result
    A->>R: Lua publishes if token and generations still match
    A->>R: Compare and delete owned lease
    B->>R: Read published result
    R-->>B: Validated result
    Note over A,B: Owner returns MISS. Follower returns COALESCED.
```

This is the healthy cold path. Followers can attempt bounded takeover after lease loss. A late or ambiguous Redis reply can occur after a command applied. The code checks the monotonic deadline before and after execution, bounds recovery, checks live state and releases only the matching lease token. An unresolved owner can yield a bounded error. [Election and cleanup](../app/coordination/singleflight.py) · [Redis scripts](../app/cache/exact.py)

## Exact and semantic cache

```mermaid
flowchart TD
    A["Authorized opt-in · temperature zero"] --> B["Canonical request identity and live generations"]
    B --> C{"Valid exact entry?"}
    C -->|"Yes"| D["EXACT_HIT"]
    C -->|"Miss"| E{"Approved semantic mode and FAQ input?"}
    E -->|"No"| F["Exact-key single-flight"]
    E -->|"Yes"| G["Local MiniLM · bounded concurrency"]
    G --> H["Filtered Redis FLAT cosine search"]
    H --> I{"Score, guards and live exact record valid?"}
    I -->|"Yes"| J["SEMANTIC_HIT"]
    I -->|"No or unavailable"| F
    F --> K["Eligible primary result can publish exact data"]
    K -.->|"With approved evidence and valid lease"| L["Best-effort semantic index write"]
```

A semantic hit returns an existing primary answer and adds no vector evidence. The semantic path is optional and can fall back to exact coordination when unavailable. [Exact identity](../app/cache/identity.py) · [FAQ policy](../app/cache/faq.py) · [Semantic lookup](../app/cache/semantic.py)

## Provider routing and failover

```mermaid
flowchart LR
    A["Authorized alias · capability checks"] --> B["Ordered primary and approved alternatives"]
    B --> C{"Circuit and local capacity allow dispatch?"}
    C -->|"No"| G["Advance to eligible route or return error"]
    C -->|"Yes"| D["One bounded attempt"]
    D -->|"Complete result"| E["Return · primary alone may cache"]
    D -->|"Safe rejection or known pre-delivery failure"| F{"Budget and eligible route remain?"}
    D -->|"Ambiguous delivery or terminal rejection"| H["Return mapped error"]
    F -->|"Alternative"| G
    F -->|"Final route retry eligible"| I["Jitter / Retry-After within deadline"]
    F -->|"Exhausted"| H
    G -->|"Next route exists"| C
    G -->|"None"| H
    I --> C
```

The rule-based registry checks allowed aliases and request capabilities. Breaker state is local to each worker, including its single half-open probe. Known unavailability before dispatch may advance to an alternative. Final-route retry applies only to retryable connection failures and explicit rate limits, within the shared attempt budget. [Registry](../app/routing/registry.py) · [Router](../app/routing/router.py) · [Breaker](../app/routing/breaker.py)

## Public showcase and authenticated console

```mermaid
flowchart LR
    Visitor["Visitor"] --> Static["Static public build · local verification complete"]
    Static --> Education["Architecture Explorer · conceptual simulations · historical benchmarks"]
    Static --> Guide["Live console setup guide"]
    Operator["Local console user"] --> Edge["Connected build · verified loopback TLS"]
    Edge -->|"Allowed same-origin paths"| API["Two FastAPI replicas"]
    API -->|"Bearer key + role"| Views["Member chat · tenant admin usage"]
    API --> Stores[("Private Redis / PostgreSQL")]
    API --> Telemetry["Private metrics and optional OTLP"]
```

The static build disables gateway transport and credential entry. Its Pages headers deny browser connections. The connected edge serves deep links and allows selected health and API paths. Operator telemetry and invalidation are outside its proxy allowlist. Development Vite also proxies a small route set to a local backend. [Static headers](../frontend/public/_headers) · [Hosted edge stack](../docker/hosted/compose.yaml) · [Nginx allowlist](../frontend/nginx.conf) · [Local proxy](../frontend/vite.config.ts) · [Deployment status](DEPLOYMENT_STATUS.md)
