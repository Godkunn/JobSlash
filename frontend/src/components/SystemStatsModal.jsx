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
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-sm">
      <div className="relative w-full max-w-2xl rounded-2xl border border-slate-800 bg-slate-900 shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-800 px-6 py-4 bg-slate-900/90">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-500/20 border border-indigo-500/30">
              <Activity className="h-4 w-4 text-indigo-400" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-slate-100">
                System Telemetry &amp; Automated LLM Evals
              </h2>
              <p className="text-[11px] text-slate-400">
                pgvector + FTS index health, sync pipeline status, and 35-case benchmark report
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onRefreshStats}
              disabled={isRefreshing}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs text-slate-300 hover:bg-slate-700 disabled:opacity-50 transition-colors"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${isRefreshing ? "animate-spin" : ""}`}
              />
              <span>Refresh</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-200 transition-colors"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="max-h-[80vh] overflow-y-auto p-6 space-y-6 text-xs">
          {/* Index & Users overview */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
              <div className="flex items-center justify-between text-slate-400">
                <span>Active Indexed Jobs</span>
                <Database className="h-4 w-4 text-emerald-400" />
              </div>
              <div className="mt-1.5 text-xl font-bold text-slate-100 font-mono">
                {stats?.active_jobs_count ?? 0}
              </div>
              <div className="mt-0.5 text-[11px] text-slate-500">
                Total in DB: {stats?.total_jobs_count ?? 0}
              </div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
              <div className="flex items-center justify-between text-slate-400">
                <span>User Profiles</span>
                <Users className="h-4 w-4 text-indigo-400" />
              </div>
              <div className="mt-1.5 text-xl font-bold text-slate-100 font-mono">
                {stats?.total_users_count ?? 0}
              </div>
              <div className="mt-0.5 text-[11px] text-slate-500">
                Persistent preference vectors
              </div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
              <div className="flex items-center justify-between text-slate-400">
                <span>Last Ingestion Sync</span>
                <RefreshCw className="h-4 w-4 text-cyan-400" />
              </div>
              <div className="mt-1.5 text-sm font-semibold text-slate-200">
                {lastSync ? lastSync.status || "completed" : "Seeded Benchmark"}
              </div>
              <div className="mt-0.5 text-[11px] text-slate-500">
                {lastSync
                  ? `Fetched ${lastSync.jobs_fetched ?? 0} · Dedup saved ${
                      lastSync.embedding_calls_saved ?? 0
                    }`
                  : "60+ curated benchmark roles active"}
              </div>
            </div>
          </div>

          {/* Eval Report Section */}
          <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-4 space-y-4">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-emerald-400" />
                <h3 className="text-sm font-semibold text-slate-100">
                  Automated Evaluation Harness (`eval_report`)
                </h3>
              </div>

              {eval_report ? (
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold border ${
                    eval_report.mode === "live"
                      ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                      : "border-amber-500/40 bg-amber-500/15 text-amber-300"
                  }`}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  <span>
                    Mode: {String(eval_report.mode || evalMode).toUpperCase()}
                  </span>
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full border border-slate-700 bg-slate-800 px-2.5 py-0.5 text-[11px] text-slate-400">
                  <AlertCircle className="h-3.5 w-3.5" />
                  <span>No eval_report found</span>
                </span>
              )}
            </div>

            {eval_report ? (
              <>
                {/* Retrieval Comparison Table: Pure Vector vs Hybrid RRF */}
                <div className="overflow-hidden rounded-lg border border-slate-800">
                  <table className="w-full text-left border-collapse">
                    <thead>
                      <tr className="border-b border-slate-800 bg-slate-900/90 text-[11px] uppercase tracking-wider text-slate-400">
                        <th className="py-2 px-3">Retrieval Strategy</th>
                        <th className="py-2 px-3">Recall@5</th>
                        <th className="py-2 px-3">MRR</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/70 font-mono text-xs">
                      <tr className="bg-slate-950/40">
                        <td className="py-2 px-3 font-sans text-slate-300">
                          Pure Vector (Cosine Only)
                        </td>
                        <td className="py-2 px-3 text-slate-300">
                          {formatPctOrNumber(pureVecRecall, false)}
                        </td>
                        <td className="py-2 px-3 text-slate-300">
                          {formatPctOrNumber(pureVecMrr, false)}
                        </td>
                      </tr>
                      <tr className="bg-indigo-500/10">
                        <td className="py-2 px-3 font-sans font-semibold text-indigo-300">
                          Hybrid RRF (pgvector + FTS + Boosts)
                        </td>
                        <td className="py-2 px-3 font-semibold text-emerald-400">
                          {formatPctOrNumber(hybridRecall, false)}
                        </td>
                        <td className="py-2 px-3 font-semibold text-emerald-400">
                          {formatPctOrNumber(hybridMrr, false)}
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                {/* Agent & Latency metrics */}
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                  <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5">
                    <span className="text-[10px] uppercase tracking-wider text-slate-400 block">
                      Filter Extraction
                    </span>
                    <span className="mt-1 block text-sm font-mono font-semibold text-emerald-300">
                      {formatPctOrNumber(filterAcc, true)}
                    </span>
                  </div>

                  <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5">
                    <span className="text-[10px] uppercase tracking-wider text-slate-400 block">
                      Tool &amp; Memory Acc
                    </span>
                    <span className="mt-1 block text-sm font-mono font-semibold text-indigo-300">
                      {formatPctOrNumber(toolMemAcc, true)}
                    </span>
                  </div>

                  <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5">
                    <span className="text-[10px] uppercase tracking-wider text-slate-400 block">
                      Faithfulness / Guard
                    </span>
                    <span className="mt-1 block text-sm font-mono font-semibold text-cyan-300">
                      {formatPctOrNumber(faithfulness, true)}
                    </span>
                  </div>

                  <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5">
                    <span className="text-[10px] uppercase tracking-wider text-slate-400 flex items-center gap-1">
                      <Gauge className="h-3 w-3 text-amber-400" />
                      <span>p50 / p95 Latency</span>
                    </span>
                    <span className="mt-1 block text-sm font-mono font-semibold text-amber-300">
                      {p50Latency !== null ? `${Math.round(p50Latency)}ms` : "—"}{" "}
                      /{" "}
                      {p95Latency !== null ? `${Math.round(p95Latency)}ms` : "—"}
                    </span>
                  </div>
                </div>
              </>
            ) : (
              <p className="text-slate-400">
                Run <code className="text-indigo-300">python -m evals.run_evals</code> in the backend container to generate <code className="text-indigo-300">evals/latest_report.json</code>.
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
