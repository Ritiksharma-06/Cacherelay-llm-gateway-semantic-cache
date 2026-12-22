"""Run on the Compose host after compose_smoke.py with GRAFANA_PASSWORD set."""

import json
import os
import subprocess
import time
from typing import Any

import httpx


def check_ratios(panels: list[dict[str, Any]]) -> None:
    """Exercise the provisioned formulas with fixed counters on two replicas."""
    by_id = {panel["id"]: panel["targets"] for panel in panels}

    def series(metric: str, increment: int) -> dict[str, str]:
        # Whole events per second keep rate() exact at a 15-second cadence.
        return {"series": "cacherelay_" + metric, "values": f"0+{15 * increment}x4"}

    def check(panel: int, target: int, expected: float | None) -> dict[str, object]:
        expr = by_id[panel][target]["expr"].replace("$__rate_interval", "1m")
        samples = [] if expected is None else [{"labels": "{}", "value": expected}]
        return {"expr": expr, "eval_time": "1m", "exp_samples": samples}

    # Eight cache-eligible successes, two bypasses, two errors and four
    # non-chat requests per second. Five generation calls include a retry.
    workload = [
        series(f'requests_total{{route="chat",status="200",cache="{outcome}"}}', n)
        for outcome, n in [
            ("MISS", 2),
            ("EXACT_HIT", 4),
            ("SEMANTIC_HIT", 1),
            ("COALESCED", 1),
            ("BYPASS", 2),
        ]
    ] + [
        series('requests_total{route="chat",status="503",cache="MISS"}', 2),
        series('requests_total{route="models",status="200",cache="BYPASS"}', 4),
        series('successful_chats_total{instance="a"}', 6),
        series('successful_chats_total{instance="b"}', 4),
        series('successful_chat_attempts_total{instance="a"}', 4),
        series('successful_chat_attempts_total{instance="b"}', 1),
    ]
    cases = [
        {
            "interval": "15s",
            "input_series": workload,
            "promql_expr_test": [
                check(2, 0, 0.125),
                check(4, 0, 0.5),
                check(4, 1, 0.125),
                check(4, 2, 0.125),
                check(5, 0, 0.5),
            ],
        },
        {
            "interval": "15s",
            "input_series": [
                series("successful_chats_total", 2),
                series("successful_chat_attempts_total", 3),
            ],
            "promql_expr_test": [check(5, 0, -0.5)],
        },
        {
            "interval": "15s",
            "input_series": [
                series("successful_chats_total", 0),
                series("successful_chat_attempts_total", 0),
            ],
            "promql_expr_test": [check(5, 0, None)],
        },
    ]
    subprocess.run(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "prometheus",
            "promtool",
            "test",
            "rules",
            "/dev/stdin",
        ],
        input=json.dumps({"tests": cases}),
        text=True,
        check=True,
        timeout=15,
    )


def smoke() -> None:
    port = int(os.environ.get("GRAFANA_PORT", "3000"))
    gateway = int(os.environ.get("GATEWAY_PORT", "8000"))
    assert httpx.get(f"http://127.0.0.1:{gateway}/metrics", trust_env=False).status_code == 403
    with httpx.Client(
        base_url=f"http://127.0.0.1:{port}",
        trust_env=False,
        auth=("admin", os.environ["GRAFANA_PASSWORD"]),
    ) as client:
        dashboard = client.get("/api/dashboards/uid/cacherelay").raise_for_status().json()
        assert dashboard["meta"]["provisioned"]
        assert (
            client.get("/api/datasources/uid/prometheus").raise_for_status().json()["url"]
            == "http://prometheus:9090"
        )
        panels = dashboard["dashboard"]["panels"]
        assert len(panels) >= 20
        check_ratios(panels)
        queries = 0

        def query(expr: str) -> list[object]:
            response = client.get(
                "/api/datasources/proxy/uid/prometheus/api/v1/query", params={"query": expr}
            )
            response.raise_for_status()
            payload = response.json()
            assert payload["status"] == "success", expr
            return list(payload["data"]["result"])

        # The scrape runs on its own five-second cadence.
        deadline = time.monotonic() + 15
        while not (
            query('up{job="cacherelay"} == 1')
            and query("sum(cacherelay_provider_calls_total) > 0")
            and query("sum(cacherelay_accounting_persisted_total) > 0")
        ):
            assert time.monotonic() < deadline, (
                "No successful gateway scrape with persisted traffic"
            )
            time.sleep(1)
        for panel in panels:
            assert panel["datasource"]["uid"] == "prometheus"
            for target in panel["targets"]:
                query(target["expr"].replace("$__rate_interval", "1m"))
                queries += 1
        print(
            f"Gateway scraped, Grafana provisioned, {len(panels)} panels, {queries} queries valid"
        )


if __name__ == "__main__":
    smoke()
