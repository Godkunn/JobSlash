import React from "react";
import {
  Briefcase,
  Building2,
  MapPin,
  Globe,
  IndianRupee,
  Clock,
  Bookmark,
  X,
  ExternalLink,
  CheckCircle2,
  BarChart3,
} from "lucide-react";

function formatInrSalary(job) {
  if (job.salary_raw) {
    return job.salary_raw;
  }
  const min = job.salary_min_inr;
  const max = job.salary_max_inr;
  if (!min && !max) return "Competitive";
  const fmt = (val) => {
    if (val >= 100000) {
      return `₹${(val / 100000).toFixed(1).replace(/\.0$/, "")}L`;
    }
    return `₹${Math.round(val / 1000)}k`;
  };
  if (min && max && min !== max) {
    return `${fmt(min)} – ${fmt(max)}`;
  }
  return fmt(min || max);
}

function formatPostedAgo(postedAt) {
  if (!postedAt) return "Recently";
  try {
    const dt = new Date(postedAt);
    const diffMs = Date.now() - dt.getTime();
    if (Number.isNaN(diffMs) || diffMs < 0) return "Just now";
    const hours = Math.floor(diffMs / (1000 * 60 * 60));
    if (hours < 1) return "Just now";
    if (hours < 24) return `${hours}h ago`;
    const days = Math.floor(hours / 24);
    if (days < 30) return `${days}d ago`;
    return dt.toLocaleDateString();
  } catch {
    return "Recently";
  }
}

function ScoreBreakdownBar({ score_breakdown, match_score }) {
  const sb = score_breakdown || null;
  const finalScore = sb?.final_score ?? match_score ?? null;
  if (finalScore === null && !sb) return null;

  const rrfVal = sb?.rrf_norm ?? sb?.rrf_score ?? 0;
  const recencyVal = sb?.recency_boost ?? 0;
  const skillVal = sb?.skill_overlap ?? 0;
  const affinityVal = sb?.affinity_boost ?? 0;
  const pct = Math.min(100, Math.max(5, Math.round((finalScore || 0) * 100)));

  return (
    <div className="mt-3 rounded-xl border border-slate-800/80 bg-slate-950/70 p-2.5 text-[11px]">
      <div className="flex items-center justify-between text-slate-300 mb-1.5">
        <span className="inline-flex items-center gap-1 font-medium text-indigo-300">
          <BarChart3 className="h-3.5 w-3.5 text-indigo-400" />
          <span>Match Score Breakdown</span>
        </span>
        <span className="font-mono font-semibold text-emerald-400">
          {((finalScore || 0) * 100).toFixed(1)}%
        </span>
      </div>

      <div className="h-1.5 w-full rounded-full bg-slate-800 overflow-hidden mb-2">
        <div
          className="h-full rounded-full bg-gradient-to-r from-indigo-500 via-cyan-400 to-emerald-400 transition-all"
          style={{ width: `${pct}%` }}
        />
      </div>

      {sb && (
        <div className="grid grid-cols-4 gap-1.5 text-[10px] text-slate-400 font-mono">
          <div className="rounded bg-slate-900/80 px-1.5 py-1 border border-slate-800/60">
            <span className="block text-slate-500">RRF</span>
            <span className="text-slate-200">{Number(rrfVal).toFixed(2)}</span>
          </div>
          <div className="rounded bg-slate-900/80 px-1.5 py-1 border border-slate-800/60">
            <span className="block text-slate-500">Skills</span>
            <span className="text-emerald-300">{Number(skillVal).toFixed(2)}</span>
          </div>
          <div className="rounded bg-slate-900/80 px-1.5 py-1 border border-slate-800/60">
            <span className="block text-slate-500">Recency</span>
            <span className="text-cyan-300">{Number(recencyVal).toFixed(2)}</span>
          </div>
          <div className="rounded bg-slate-900/80 px-1.5 py-1 border border-slate-800/60">
            <span className="block text-slate-500">Affinity</span>
            <span
              className={
                affinityVal >= 0 ? "text-amber-300" : "text-rose-400"
              }
            >
              {affinityVal >= 0 ? "+" : ""}
              {Number(affinityVal).toFixed(2)}
            </span>
          </div>
        </div>
      )}
    </div>
  );
}

export default function JobCardList({
  jobs,
  savedJobIds,
  dismissedJobIds,
  onFeedback,
  isFeedLoading,
  searchLabel,
}) {
  const visibleJobs = (jobs || []).filter(
    (job) => !dismissedJobIds?.has(job.id)
  );

  return (
    <div className="flex flex-col h-full rounded-2xl border border-slate-800/90 bg-slate-900/60 backdrop-blur-sm overflow-hidden shadow-xl">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-slate-800/80 px-4 py-3 bg-slate-900/90">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-emerald-500/15 border border-emerald-500/30">
            <Briefcase className="h-4 w-4 text-emerald-400" />
          </div>
          <div>
            <h2 className="text-sm font-semibold text-slate-100">
              {searchLabel || "Ranked Tech Roles"}
            </h2>
            <p className="text-[11px] text-slate-400">
              Showing {visibleJobs.length} active role{visibleJobs.length === 1 ? "" : "s"}
            </p>
          </div>
        </div>
      </div>

      {/* Cards container */}
      <div className="flex-1 overflow-y-auto p-4 space-y-3.5">
        {isFeedLoading ? (
          <div className="space-y-3">
            {[1, 2, 3, 4].map((n) => (
              <div
                key={n}
                className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 animate-pulse space-y-3"
              >
                <div className="h-4 w-2/3 rounded bg-slate-800" />
                <div className="h-3 w-1/3 rounded bg-slate-800" />
                <div className="flex gap-2">
                  <div className="h-5 w-16 rounded-full bg-slate-800" />
                  <div className="h-5 w-16 rounded-full bg-slate-800" />
                </div>
              </div>
            ))}
          </div>
        ) : visibleJobs.length === 0 ? (
          <div className="flex flex-col items-center justify-center h-full text-center py-12 px-4 space-y-2">
            <Briefcase className="h-8 w-8 text-slate-600" />
            <h3 className="text-sm font-medium text-slate-300">
              No matching roles in current view
            </h3>
            <p className="text-xs text-slate-500 max-w-xs">
              Try relaxing salary, location, or keyword exclusions in the chat to broaden hybrid search results.
            </p>
          </div>
        ) : (
          visibleJobs.map((job, index) => {
            const isSaved = savedJobIds?.has(job.id);
            const matchedSkills = Array.isArray(job.matched_skills)
              ? job.matched_skills
              : [];
            const matchedLower = new Set(
              matchedSkills.map((s) => String(s).toLowerCase())
            );
            const allSkills = Array.isArray(job.skills) ? job.skills : [];

            return (
              <div
                key={job.id || index}
                className="group rounded-xl border border-slate-800/90 bg-slate-900/90 p-4 hover:border-indigo-500/50 transition-all shadow-sm"
              >
                {/* Top row: Rank + Title + Actions */}
                <div className="flex items-start justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="inline-flex items-center justify-center rounded-md bg-indigo-500/15 border border-indigo-500/30 px-1.5 py-0.5 text-[10px] font-mono font-semibold text-indigo-300">
                        #{index + 1}
                      </span>
                      <h3 className="text-sm font-semibold text-slate-100 group-hover:text-indigo-300 transition-colors">
                        {job.title}
                      </h3>
                      {job.experience_level && (
                        <span className="rounded-md bg-slate-800 px-2 py-0.5 text-[10px] uppercase tracking-wider text-slate-300 border border-slate-700/70">
                          {job.experience_level}
                        </span>
                      )}
                    </div>

                    <div className="flex items-center gap-3 flex-wrap text-xs text-slate-400">
                      <span className="inline-flex items-center gap-1 font-medium text-slate-300">
                        <Building2 className="h-3.5 w-3.5 text-slate-400" />
                        {job.company}
                      </span>
                      <span className="inline-flex items-center gap-1">
                        <MapPin className="h-3.5 w-3.5 text-slate-400" />
                        {job.location || "Flexible"}
                      </span>
                      {job.is_remote && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 border border-emerald-500/30 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                          <Globe className="h-3 w-3" />
                          Remote
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Save & Dismiss buttons */}
                  <div className="flex items-center gap-1.5 shrink-0">
                    <button
                      type="button"
                      onClick={() => onFeedback(job.id, "save")}
                      title="Save role to boost similar jobs"
                      className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors ${
                        isSaved
                          ? "border-emerald-500/50 bg-emerald-500/20 text-emerald-300"
                          : "border-slate-700/80 bg-slate-800/70 text-slate-300 hover:border-indigo-500/50 hover:text-indigo-300"
                      }`}
                    >
                      <Bookmark className="h-3.5 w-3.5" />
                      <span>{isSaved ? "Saved" : "Save"}</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => onFeedback(job.id, "dismiss")}
                      title="Dismiss role"
                      className="inline-flex items-center justify-center rounded-lg border border-slate-700/80 bg-slate-800/70 p-1.5 text-slate-400 hover:border-rose-500/50 hover:bg-rose-500/10 hover:text-rose-300 transition-colors"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                {/* Meta row: Salary + Posted + Source */}
                <div className="mt-2.5 flex items-center gap-4 flex-wrap text-xs text-slate-400">
                  <span className="inline-flex items-center gap-1 font-medium text-amber-300/90">
                    <IndianRupee className="h-3.5 w-3.5" />
                    {formatInrSalary(job)}
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <Clock className="h-3.5 w-3.5 text-slate-500" />
                    {formatPostedAgo(job.posted_at)}
                  </span>
                  {job.source && (
                    <span className="rounded bg-slate-800/90 px-1.5 py-0.5 text-[10px] font-mono text-slate-400">
                      via {job.source}
                    </span>
                  )}
                </div>

                {/* Skills chips */}
                {(allSkills.length > 0 || matchedSkills.length > 0) && (
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {allSkills.map((skill) => {
                      const isMatch = matchedLower.has(
                        String(skill).toLowerCase()
                      );
                      return (
                        <span
                          key={skill}
                          className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium border ${
                            isMatch
                              ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                              : "border-slate-700/70 bg-slate-800/70 text-slate-300"
                          }`}
                        >
                          {isMatch && (
                            <CheckCircle2 className="h-3 w-3 text-emerald-400" />
                          )}
                          {skill}
                        </span>
                      );
                    })}
                  </div>
                )}

                {/* Score breakdown */}
                <ScoreBreakdownBar
                  score_breakdown={job.score_breakdown}
                  match_score={job.match_score}
                />

                {/* Bottom row: ID + Apply link */}
                <div className="mt-3 pt-2.5 border-t border-slate-800/70 flex items-center justify-between text-xs">
                  <span className="font-mono text-[10px] text-slate-500 truncate max-w-[180px]">
                    ID: {job.id}
                  </span>
                  {job.apply_url && (
                    <a
                      href={job.apply_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      onClick={() => onFeedback(job.id, "apply_click")}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600/90 hover:bg-indigo-500 px-3 py-1.5 text-xs font-medium text-white transition-colors shadow-sm"
                    >
                      <span>Apply Now</span>
                      <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                  )}
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
