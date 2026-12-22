import statistics
import time

from odoo import api, models


class McpBenchmark(models.AbstractModel):
    _name = "mcp.benchmark"
    _description = "MCP Performance Benchmark"

    @api.model
    def run_all(self, iterations=200, model="res.partner"):
        results = [
            self.bench_schema_cache(iterations=iterations),
            self.bench_tool_dispatch("search_records", {"model": model, "limit": 20},
                                     iterations=iterations),
            self.bench_tool_dispatch("search_count", {"model": model},
                                     iterations=iterations),
            self.bench_tool_dispatch("read_group",
                                     {"model": model, "groupby": ["company_id"],
                                      "aggregates": ["__count"]},
                                     iterations=max(iterations // 4, 10)),
            self.bench_tool_list(iterations=max(iterations // 4, 10)),
        ]
        report = self._format(results, model)
        return {"rows": results, "report": report}

    @api.model
    def bench_schema_cache(self, iterations=200):
        Mixin = self.env["mcp.tool.mixin"]
        meta = Mixin._tool_meta("search_records") or {}
        params = meta.get("params") or []

        cold = []
        for _ in range(max(iterations // 10, 5)):
            Mixin._invalidate_discovery()
            start = time.perf_counter()
            Mixin._schema_for("search_records", params)
            cold.append((time.perf_counter() - start) * 1000)

        Mixin._schema_for("search_records", params)
        warm = []
        for _ in range(iterations):
            start = time.perf_counter()
            Mixin._schema_for("search_records", params)
            warm.append((time.perf_counter() - start) * 1000)

        return {
            "name": "schema build (cold)",
            **self._stats(cold),
        }, {
            "name": "schema build (cached)",
            **self._stats(warm),
        }

    @api.model
    def bench_tool_dispatch(self, tool_name, arguments, iterations=200):
        Mixin = self.env["mcp.tool.mixin"]
        timings = []
        errors = 0
        for _ in range(iterations):
            start = time.perf_counter()
            try:
                Mixin._dispatch(tool_name, dict(arguments), surface="mcp",
                                user=self.env.user)
            except Exception:
                errors += 1
            timings.append((time.perf_counter() - start) * 1000)
        return {"name": "tools/call %s" % tool_name, "errors": errors,
                **self._stats(timings)}

    @api.model
    def bench_tool_list(self, iterations=50):
        Mixin = self.env["mcp.tool.mixin"]
        timings = []
        for _ in range(iterations):
            start = time.perf_counter()
            Mixin._list_tools(surface="mcp")
            timings.append((time.perf_counter() - start) * 1000)
        return {"name": "tools/list", **self._stats(timings)}

    @staticmethod
    def _stats(timings):
        ordered = sorted(timings)
        if not ordered:
            return {"n": 0}
        def pct(fraction):
            index = min(int(len(ordered) * fraction), len(ordered) - 1)
            return round(ordered[index], 3)
        return {
            "n": len(ordered),
            "mean_ms": round(statistics.fmean(ordered), 3),
            "p50_ms": pct(0.50),
            "p95_ms": pct(0.95),
            "p99_ms": pct(0.99),
            "max_ms": round(ordered[-1], 3),
            "per_sec": round(1000.0 / statistics.fmean(ordered), 1) if ordered else 0,
        }

    def _format(self, results, model):
        flat = []
        for row in results:
            flat.extend(row if isinstance(row, tuple) else [row])
        count = self.env[model].search_count([])
        lines = [
            "MCP benchmark - %s rows in %s, Odoo %s" % (
                count, model, self.env["ir.module.module"].sudo().search(
                    [("name", "=", "base")], limit=1).installed_version or "?"),
            "",
            "| Operation | n | mean ms | p50 | p95 | p99 | max | calls/s |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for row in flat:
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
                row.get("name"), row.get("n"), row.get("mean_ms"), row.get("p50_ms"),
                row.get("p95_ms"), row.get("p99_ms"), row.get("max_ms"), row.get("per_sec")))
        return "\n".join(lines)
