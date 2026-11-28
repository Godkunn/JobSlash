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
  FileCode2,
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

  const numericScore = Number(finalScore ?? 0);
  const rawPct = numericScore <= 1 ? numericScore * 100 : numericScore;
  const pct = Math.min(100, Math.max(0, rawPct));
  const barWidth = Math.min(100, Math.max(4, pct));

  return (
    <div className="mt-2.5 rounded-lg border border-zinc-200/80 dark:border-zinc-800/80 bg-zinc-50/80 dark:bg-zinc-950/70 p-2.5 text-[11px]">
      <div className="flex items-center justify-between text-zinc-700 dark:text-zinc-300 mb-1.5">
        <span className="inline-flex items-center gap-1 font-medium text-violet-600 dark:text-violet-300">
          <BarChart3 className="h-3.5 w-3.5 text-violet-500 dark:text-violet-400" />
          <span>Match Score</span>
        </span>
        <span className="font-mono font-semibold text-emerald-600 dark:text-emerald-400 tabular-nums">
          {pct.toFixed(1)}%
        </span>
      </div>

      <div className="h-1.5 w-full rounded-full bg-zinc-200 dark:bg-zinc-800 overflow-hidden mb-2">
        <div
          className="h-full rounded-full bg-gradient-to-r from-violet-500 to-emerald-400 transition-all"
          style={{ width: `${barWidth}%` }}
        />
      </div>

      {sb && (
        <div className="grid grid-cols-4 gap-1.5 text-[10px] text-zinc-500 dark:text-zinc-400 font-mono tabular-nums">
          <div className="rounded bg-white dark:bg-zinc-900/90 px-1.5 py-1 border border-zinc-200/70 dark:border-zinc-800/70">
            <span className="block text-zinc-400 dark:text-zinc-500">RRF</span>
            <span className="text-zinc-800 dark:text-zinc-200">{Number(rrfVal).toFixed(2)}</span>
          </div>
          <div className="rounded bg-white dark:bg-zinc-900/90 px-1.5 py-1 border border-zinc-200/70 dark:border-zinc-800/70">
            <span className="block text-zinc-400 dark:text-zinc-500">Skills</span>
            <span className="text-emerald-600 dark:text-emerald-300">{Number(skillVal).toFixed(2)}</span>
          </div>
          <div className="rounded bg-white dark:bg-zinc-900/90 px-1.5 py-1 border border-zinc-200/70 dark:border-zinc-800/70">
            <span className="block text-zinc-400 dark:text-zinc-500">Recency</span>
            <span className="text-cyan-600 dark:text-cyan-300">{Number(recencyVal).toFixed(2)}</span>
          </div>
          <div className="rounded bg-white dark:bg-zinc-900/90 px-1.5 py-1 border border-zinc-200/70 dark:border-zinc-800/70">
            <span className="block text-zinc-400 dark:text-zinc-500">Affinity</span>
            <span
              className={
                affinityVal >= 0
                  ? "text-amber-600 dark:text-amber-300"
                  : "text-rose-500 dark:text-rose-400"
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
  onTailorJob,
  isFeedLoading,
  searchLabel,
}) {
  const visibleJobs = (jobs || []).filter(
    (job) => !dismissedJobIds?.has(job.id)
  );

  return (
    <div className="flex flex-col h-full rounded-xl border border-zinc-200 dark:border-zinc-800/90 bg-white dark:bg-zinc-900/70 overflow-hidden shadow-sm">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-zinc-200 dark:border-zinc-800/80 px-4 py-2.5 bg-zinc-50/70 dark:bg-zinc-900/90">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-emerald-500/15 border border-emerald-500/30">
            <Briefcase className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
          </div>
          <div className="min-w-0">
            <h2 className="text-xs font-semibold text-zinc-900 dark:text-zinc-100 truncate">
              {searchLabel || "Ranked Tech Roles"}
            </h2>
            <p className="text-[11px] text-zinc-500 dark:text-zinc-400 tabular-nums">
              {visibleJobs.length} active role{visibleJobs.length === 1 ? "" : "s"}
            </p>
          </div>
        </div>
      </div>

      {/* Cards */}
      <div className="flex-1 overflow-y-auto p-3 sm:p-4 space-y-3">
        {isFeedLoading ? (
          <div className="space-y-3">
            {[1, 2, 3, 4].map((n) => (
              <div
                key={n}
                className="rounded-xl border border-zinc-200 dark:border-zinc-800 bg-zinc-50 dark:bg-zinc-900/80 p-3.5 animate-pulse space-y-2.5"
              >
                <div className="h-4 w-2/3 rounded bg-zinc-200 dark:bg-zinc-800" />
                <div className="h-3 w-1/3 rounded bg-zinc-200 dark:bg-zinc-800" />
                <div className="flex gap-2">
                  <div className="h-5 w-16 rounded-full bg-zinc-200 dark:bg-zinc-800" />
                  <div className="h-5 w-16 rounded-full bg-zinc-200 dark:bg-zinc-800" />
                </div>
              </div>
            ))}
          </div>
        ) : visibleJobs.length === 0 ? (
          <div className="flex flex-col items-center justify-center h-full text-center py-12 px-4 space-y-2">
            <Briefcase className="h-7 w-7 text-zinc-400 dark:text-zinc-600" />
            <h3 className="text-sm font-medium text-zinc-700 dark:text-zinc-300">
              No matching roles in current view
            </h3>
            <p className="text-xs text-zinc-500 max-w-xs">
              Try relaxing salary, location, or keyword exclusions in Copilot to broaden hybrid search results.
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
              <article
                key={job.id || index}
                className="group rounded-xl border border-zinc-200 dark:border-zinc-800/90 bg-white dark:bg-zinc-900/90 p-3.5 hover:border-violet-500/50 transition-all shadow-sm"
              >
                {/* Top Row */}
                <div className="flex items-start justify-between gap-2.5">
                  <div className="space-y-1 min-w-0">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className="inline-flex items-center justify-center rounded-md bg-violet-500/10 border border-violet-500/25 px-1.5 py-0.5 text-[10px] font-mono font-semibold text-violet-600 dark:text-violet-300 tabular-nums">
                        #{index + 1}
                      </span>
                      <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100 group-hover:text-violet-600 dark:group-hover:text-violet-300 transition-colors">
                        {job.title}
                      </h3>
                      {job.role_type === "internship" && (
                        <span className="rounded-md bg-emerald-500/10 border border-emerald-500/25 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-emerald-600 dark:text-emerald-300">
                          Intern
                        </span>
                      )}
                      {job.experience_level && (
                        <span className="rounded-md bg-zinc-100 dark:bg-zinc-800 px-1.5 py-0.5 text-[10px] uppercase tracking-wider text-zinc-600 dark:text-zinc-300 border border-zinc-200 dark:border-zinc-700/70">
                          {job.experience_level}
                        </span>
                      )}
                    </div>

                    <div className="flex items-center gap-x-3 gap-y-1 flex-wrap text-xs text-zinc-500 dark:text-zinc-400">
                      <span className="inline-flex items-center gap-1 font-medium text-zinc-700 dark:text-zinc-300">
                        <Building2 className="h-3.5 w-3.5 text-zinc-400" />
                        {job.company}
                      </span>
                      <span className="inline-flex items-center gap-1">
                        <MapPin className="h-3.5 w-3.5 text-zinc-400" />
                        {job.location || "Flexible"}
                      </span>
                      {job.is_remote && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/10 border border-emerald-500/25 px-2 py-0.5 text-[10px] font-medium text-emerald-600 dark:text-emerald-300">
                          <Globe className="h-2.5 w-2.5" />
                          Remote
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Save & Dismiss */}
                  <div className="flex items-center gap-1.5 shrink-0">
                    <button
                      type="button"
                      onClick={() => onFeedback(job.id, "save")}
                      title="Save role to boost similar jobs"
                      className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                        isSaved
                          ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"
                          : "border-zinc-200 dark:border-zinc-700/80 bg-zinc-50 dark:bg-zinc-800/70 text-zinc-600 dark:text-zinc-300 hover:border-violet-500/50 hover:text-violet-600 dark:hover:text-violet-300"
                      }`}
                    >
                      <Bookmark className="h-3 w-3" />
                      <span>{isSaved ? "Saved" : "Save"}</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => onFeedback(job.id, "dismiss")}
                      title="Dismiss role"
                      className="inline-flex items-center justify-center rounded-lg border border-zinc-200 dark:border-zinc-700/80 bg-zinc-50 dark:bg-zinc-800/70 p-1.5 text-zinc-400 hover:border-rose-500/40 hover:bg-rose-500/10 hover:text-rose-500 dark:hover:text-rose-300 transition-colors"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </div>
                </div>

                {/* Meta Row */}
                <div className="mt-2 flex items-center gap-3.5 flex-wrap text-[11px] text-zinc-500 dark:text-zinc-400">
                  <span className="inline-flex items-center gap-1 font-medium text-amber-600 dark:text-amber-300 tabular-nums">
                    <IndianRupee className="h-3 w-3" />
                    {formatInrSalary(job)}
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <Clock className="h-3 w-3 text-zinc-400 dark:text-zinc-500" />
                    {formatPostedAgo(job.posted_at)}
                  </span>
                  {job.source && (
                    <span className="rounded bg-zinc-100 dark:bg-zinc-800/90 px-1.5 py-0.5 text-[10px] font-mono text-zinc-500 dark:text-zinc-400">
                      via {job.source}
                    </span>
                  )}
                </div>

                {/* Skills */}
                {(allSkills.length > 0 || matchedSkills.length > 0) && (
                  <div className="mt-2.5 flex flex-wrap gap-1.5">
                    {allSkills.slice(0, 10).map((skill) => {
                      const isMatch = matchedLower.has(
                        String(skill).toLowerCase()
                      );
                      return (
                        <span
                          key={skill}
                          className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[10px] font-medium border ${
                            isMatch
                              ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
                              : "border-zinc-200 dark:border-zinc-800 bg-zinc-50 dark:bg-zinc-800/60 text-zinc-600 dark:text-zinc-300"
                          }`}
                        >
                          {isMatch && (
                            <CheckCircle2 className="h-2.5 w-2.5 text-emerald-500 dark:text-emerald-400" />
                          )}
                          {skill}
                        </span>
                      );
                    })}
                  </div>
                )}

                {/* Score Breakdown */}
                <ScoreBreakdownBar
                  score_breakdown={job.score_breakdown}
                  match_score={job.match_score}
                />

                {/* Footer */}
                <div className="mt-2.5 pt-2.5 border-t border-zinc-100 dark:border-zinc-800/70 flex items-center justify-between gap-2 text-xs">
                  <span className="font-mono text-[10px] text-zinc-400 dark:text-zinc-500 truncate max-w-[140px] sm:max-w-[190px]">
                    ID: {job.id}
                  </span>
                  <div className="flex items-center gap-2 shrink-0">
                    {onTailorJob && (
                      <button
                        type="button"
                        onClick={() => onTailorJob(job)}
                        className="inline-flex items-center gap-1 rounded-lg border border-zinc-200 dark:border-zinc-700/80 bg-zinc-50 dark:bg-zinc-800/80 px-2.5 py-1.5 text-[11px] font-medium text-zinc-700 dark:text-zinc-200 hover:border-violet-500/50 hover:text-violet-600 dark:hover:text-violet-300 transition-colors"
                      >
                        <FileCode2 className="h-3 w-3 text-violet-500 dark:text-violet-400" />
                        <span>Tailor Resume</span>
                      </button>
                    )}
                    {job.apply_url && (
                      <a
                        href={job.apply_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        onClick={() => onFeedback(job.id, "apply_click")}
                        className="inline-flex items-center gap-1 rounded-lg bg-violet-600 hover:bg-violet-500 px-3 py-1.5 text-[11px] font-medium text-white transition-colors shadow-sm"
                      >
                        <span>Apply Now</span>
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>
                </div>
              </article>
            );
          })
        )}
      </div>
    </div>
  );
}
