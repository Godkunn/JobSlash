import React from "react";
import {
  Activity,
  X,
  Database,
  Users,
  RefreshCw,
  ShieldCheck,
  Gauge,
  CheckCircle2,
  AlertCircle,
} from "lucide-react";

function findNumericLeaf(obj, matcher) {
  if (!obj || typeof obj !== "object") return null;
  const entries = [];
  const walk = (node, path = "") => {
    if (!node || typeof node !== "object") return;
    Object.entries(node).forEach(([k, v]) => {
      const nextPath = path ? `${path}.${k.toLowerCase()}` : k.toLowerCase();
      if (typeof v === "number" && Number.isFinite(v)) {
        entries.push([nextPath, v]);
      } else if (v && typeof v === "object") {
        walk(v, nextPath);
      }
    });
  };
  walk(obj);
  const hit = entries.find(([p]) => matcher(p));
  return hit ? hit[1] : null;
}

function formatPctOrNumber(val, isPercent = true) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) {
    return "—";
  }
  const num = Number(val);
  if (isPercent) {
    const pct = num <= 1.0 ? num * 100 : num;
    return `${pct.toFixed(1)}%`;
  }
  return num.toFixed(2);
}

export default function SystemStatsModal({
  isOpen,
  onClose,
  stats,
  onRefreshStats,
  isRefreshing,
}) {
  if (!isOpen) return null;

  const eval_report = stats?.eval_report || null;
  const evalMode = eval_report ? eval_report.mode : null;
  const lastSync = stats?.last_sync || null;

  const pureVecRecall = findNumericLeaf(
    eval_report,
    (p) =>
      (p.includes("pure_vector") || p.includes("vector")) &&
      !p.includes("hybrid") &&
      p.includes("recall")
  );
  const pureVecMrr = findNumericLeaf(
    eval_report,
    (p) =>
      (p.includes("pure_vector") || p.includes("vector")) &&
      !p.includes("hybrid") &&
      p.includes("mrr")
  );
  const hybridRecall = findNumericLeaf(
    eval_report,
    (p) => (p.includes("hybrid") || p.includes("rrf")) && p.includes("recall")
  );
  const hybridMrr = findNumericLeaf(
    eval_report,
    (p) => (p.includes("hybrid") || p.includes("rrf")) && p.includes("mrr")
  );
  const filterAcc = findNumericLeaf(
    eval_report,
    (p) => p.includes("filter")
  );
  const toolMemAcc = findNumericLeaf(
    eval_report,
    (p) => (p.includes("tool") || p.includes("memory")) && !p.includes("latency")
  );
  const faithfulness = findNumericLeaf(
    eval_report,
    (p) => p.includes("faithful")
  );
  const p50Latency = findNumericLeaf(eval_report, (p) => p.includes("p50"));
  const p95Latency = findNumericLeaf(eval_report, (p) => p.includes("p95"));

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/70 p-3 sm:p-4 backdrop-blur-sm">
      <div className="relative w-full max-w-2xl rounded-2xl border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900 shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-zinc-200 dark:border-zinc-800 px-5 py-3.5 bg-zinc-50/80 dark:bg-zinc-900/90">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-violet-500/15 border border-violet-500/30">
              <Activity className="h-4 w-4 text-violet-600 dark:text-violet-400" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                System Telemetry &amp; Automated LLM Evals
              </h2>
              <p className="text-[11px] text-zinc-500 dark:text-zinc-400">
                pgvector + FTS index health, sync pipeline &amp; 35-case benchmark
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={onRefreshStats}
              disabled={isRefreshing}
              className="inline-flex items-center gap-1 rounded-lg border border-zinc-200 dark:border-zinc-700 bg-white dark:bg-zinc-800 px-2.5 py-1.5 text-xs text-zinc-600 dark:text-zinc-300 hover:bg-zinc-100 dark:hover:bg-zinc-700 disabled:opacity-50 transition-colors"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${isRefreshing ? "animate-spin" : ""}`}
              />
              <span className="hidden sm:inline">Refresh</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close stats modal"
              className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-100 dark:hover:bg-zinc-800 hover:text-zinc-700 dark:hover:text-zinc-200 transition-colors"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="max-h-[82vh] overflow-y-auto p-5 space-y-5 text-xs">
          {/* Overview cards */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="rounded-xl border border-zinc-200 dark:border-zinc-800 bg-zinc-50/70 dark:bg-zinc-950/70 p-3.5">
              <div className="flex items-center justify-between text-zinc-500 dark:text-zinc-400">
                <span>Active Indexed Jobs</span>
                <Database className="h-4 w-4 text-emerald-500 dark:text-emerald-400" />
              </div>
              <div className="mt-1 text-xl font-bold text-zinc-900 dark:text-zinc-100 font-mono tabular-nums">
                {stats?.active_jobs_count ?? 0}
              </div>
              <div className="mt-0.5 text-[11px] text-zinc-500">
                Total in DB: {stats?.total_jobs_count ?? 0}
              </div>
            </div>

            <div className="rounded-xl border border-zinc-200 dark:border-zinc-800 bg-zinc-50/70 dark:bg-zinc-950/70 p-3.5">
              <div className="flex items-center justify-between text-zinc-500 dark:text-zinc-400">
                <span>User Profiles</span>
                <Users className="h-4 w-4 text-violet-500 dark:text-violet-400" />
              </div>
              <div className="mt-1 text-xl font-bold text-zinc-900 dark:text-zinc-100 font-mono tabular-nums">
                {stats?.total_users_count ?? 0}
              </div>
              <div className="mt-0.5 text-[11px] text-zinc-500">
                Persistent preference vectors
              </div>
            </div>

            <div className="rounded-xl border border-zinc-200 dark:border-zinc-800 bg-zinc-50/70 dark:bg-zinc-950/70 p-3.5">
              <div className="flex items-center justify-between text-zinc-500 dark:text-zinc-400">
                <span>Last Ingestion Sync</span>
                <RefreshCw className="h-4 w-4 text-cyan-500 dark:text-cyan-400" />
              </div>
              <div className="mt-1 text-sm font-semibold text-zinc-800 dark:text-zinc-200">
                {lastSync ? lastSync.status || "completed" : "Seeded Benchmark"}
              </div>
              <div className="mt-0.5 text-[11px] text-zinc-500">
                {lastSync
                  ? `Fetched ${lastSync.jobs_fetched ?? 0} · Dedup saved ${
                      lastSync.embedding_calls_saved ?? 0
                    }`
                  : "60+ curated benchmark roles active"}
              </div>
            </div>
          </div>

          {/* Eval Report */}
          <div className="rounded-xl border border-zinc-200 dark:border-zinc-800 bg-zinc-50/80 dark:bg-zinc-950/80 p-4 space-y-4">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-emerald-500 dark:text-emerald-400" />
                <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                  Automated Evaluation Harness (eval_report)
                </h3>
              </div>

              {eval_report ? (
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full px-3 py-0.5 text-[11px] font-semibold border ${
                    eval_report.mode === "live"
                      ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"
                      : "border-amber-500/40 bg-amber-500/15 text-amber-600 dark:text-amber-300"
                  }`}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  <span>
                    Mode: {String(eval_report.mode || evalMode).toUpperCase()}
                  </span>
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full border border-zinc-200 dark:border-zinc-700 bg-zinc-100 dark:bg-zinc-800 px-2.5 py-0.5 text-[11px] text-zinc-500 dark:text-zinc-400">
                  <AlertCircle className="h-3.5 w-3.5" />
                  <span>No eval_report found</span>
                </span>
              )}
            </div>

            {eval_report ? (
              <>
                <div className="overflow-hidden rounded-lg border border-zinc-200 dark:border-zinc-800">
                  <table className="w-full text-left border-collapse">
                    <thead>
                      <tr className="border-b border-zinc-200 dark:border-zinc-800 bg-zinc-100/80 dark:bg-zinc-900/90 text-[11px] uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                        <th className="py-2 px-3">Retrieval Strategy</th>
                        <th className="py-2 px-3">Recall@5</th>
                        <th className="py-2 px-3">MRR</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-200/80 dark:divide-zinc-800/70 font-mono text-xs tabular-nums">
                      <tr className="bg-white dark:bg-zinc-950/40">
                        <td className="py-2 px-3 font-sans text-zinc-700 dark:text-zinc-300">
                          Pure Vector (Cosine Only)
                        </td>
                        <td className="py-2 px-3 text-zinc-700 dark:text-zinc-300">
                          {formatPctOrNumber(pureVecRecall, false)}
                        </td>
                        <td className="py-2 px-3 text-zinc-700 dark:text-zinc-300">
                          {formatPctOrNumber(pureVecMrr, false)}
                        </td>
                      </tr>
                      <tr className="bg-violet-500/10">
                        <td className="py-2 px-3 font-sans font-semibold text-violet-700 dark:text-violet-300">
                          Hybrid RRF (pgvector + FTS + Boosts)
                        </td>
                        <td className="py-2 px-3 font-semibold text-emerald-600 dark:text-emerald-400">
                          {formatPctOrNumber(hybridRecall, false)}
                        </td>
                        <td className="py-2 px-3 font-semibold text-emerald-600 dark:text-emerald-400">
                          {formatPctOrNumber(hybridMrr, false)}
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 tabular-nums">
                  <div className="rounded-lg border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900/70 p-2.5">
                    <span className="text-[10px] uppercase tracking-wider text-zinc-400 block">
                      Filter Extraction
                    </span>
                    <span className="mt-1 block text-sm font-mono font-semibold text-emerald-600 dark:text-emerald-300">
                      {formatPctOrNumber(filterAcc, true)}
                    </span>
                  </div>

                  <div className="rounded-lg border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900/70 p-2.5">
                    <span className="text-[10px] uppercase tracking-wider text-zinc-400 block">
                      Tool &amp; Memory Acc
                    </span>
                    <span className="mt-1 block text-sm font-mono font-semibold text-violet-600 dark:text-violet-300">
                      {formatPctOrNumber(toolMemAcc, true)}
                    </span>
                  </div>

                  <div className="rounded-lg border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900/70 p-2.5">
                    <span className="text-[10px] uppercase tracking-wider text-zinc-400 block">
                      Faithfulness / Guard
                    </span>
                    <span className="mt-1 block text-sm font-mono font-semibold text-cyan-600 dark:text-cyan-300">
                      {formatPctOrNumber(faithfulness, true)}
                    </span>
                  </div>

                  <div className="rounded-lg border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900/70 p-2.5">
                    <span className="text-[10px] uppercase tracking-wider text-zinc-400 flex items-center gap-1">
                      <Gauge className="h-3 w-3 text-amber-500 dark:text-amber-400" />
                      <span>p50 / p95 Latency</span>
                    </span>
                    <span className="mt-1 block text-sm font-mono font-semibold text-amber-600 dark:text-amber-300">
                      {p50Latency !== null ? `${Math.round(p50Latency)}ms` : "—"}{" "}
                      /{" "}
                      {p95Latency !== null ? `${Math.round(p95Latency)}ms` : "—"}
                    </span>
                  </div>
                </div>
              </>
            ) : (
              <p className="text-zinc-500 dark:text-zinc-400">
                Run <code className="text-violet-600 dark:text-violet-300">python -m evals.run_evals</code> in the backend to generate <code className="text-violet-600 dark:text-violet-300">evals/latest_report.json</code>.
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
