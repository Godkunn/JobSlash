import React, { useState, useEffect, useCallback } from "react";
import {
  Target,
  ShieldAlert,
  ExternalLink,
  Zap,
  Loader2,
  BookmarkPlus,
  Trash2,
  FileCode2,
  Copy,
  Check,
  ChevronDown,
  ChevronUp,
  Globe,
  MapPin,
  Download,
  Sparkles,
} from "lucide-react";
import {
  scanHunterJobs,
  autoPrepareTopJobs,
  fetchTrackerItems,
  createTrackerItem,
  updateTrackerItem,
  deleteTrackerItem,
  fetchSampleResume,
} from "../lib/api.js";

const TRACKER_STATUSES = ["saved", "tailored", "applied", "interviewing", "offer"];

const STATUS_BADGE_CLS = {
  saved: "border-zinc-300 dark:border-zinc-700 bg-zinc-100 dark:bg-zinc-800 text-zinc-700 dark:text-zinc-300",
  tailored: "border-violet-500/35 bg-violet-500/15 text-violet-700 dark:text-violet-300",
  applied: "border-cyan-500/35 bg-cyan-500/15 text-cyan-700 dark:text-cyan-300",
  interviewing: "border-amber-500/35 bg-amber-500/15 text-amber-700 dark:text-amber-300",
  offer: "border-emerald-500/40 bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
};

function normalizeScorePct(score) {
  if (score === null || score === undefined) return null;
  const num = Number(score);
  if (Number.isNaN(num)) return null;
  const pct = num <= 1 && num > 0 ? num * 100 : num;
  return Math.min(100, Math.max(0, pct));
}

function downloadTex(content, filename) {
  const blob = new Blob([content || ""], { type: "application/x-tex;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

export default function HuntTracker({
  userId,
  rawLatex,
  onChangeRawLatex,
  preferences,
  onTailorJob,
  showToast,
}) {
  const [query, setQuery] = useState("Python Backend Intern");
  const [roleType, setRoleType] = useState("internship");
  const [experienceLevel, setExperienceLevel] = useState("intern");
  const [location, setLocation] = useState("");
  const [isRemote, setIsRemote] = useState(true);
  const [fetchLive, setFetchLive] = useState(false);

  const [scanResult, setScanResult] = useState(null);
  const [isScanning, setIsScanning] = useState(false);
  const [isPreparing, setIsPreparing] = useState(false);

  const [trackerItems, setTrackerItems] = useState([]);
  const [isLoadingTracker, setIsLoadingTracker] = useState(true);
  const [statusFilter, setStatusFilter] = useState("all");
  const [activeSubTab, setActiveSubTab] = useState("tracker");
  const [expandedItemId, setExpandedItemId] = useState(null);
  const [copiedId, setCopiedId] = useState(null);

  const loadTracker = useCallback(async () => {
    setIsLoadingTracker(true);
    try {
      const res = await fetchTrackerItems(userId);
      const items = Array.isArray(res) ? res : res?.items || res?.tracker_items || [];
      setTrackerItems(items);
    } catch {
      // keep existing items
    } finally {
      setIsLoadingTracker(false);
    }
  }, [userId]);

  const handleScan = useCallback(
    async (overrideLive = null) => {
      setIsScanning(true);
      try {
        const res = await scanHunterJobs({
          user_id: userId,
          query: query.trim() || "",
          role_type: roleType || null,
          experience_level: experienceLevel || null,
          location: location.trim() || null,
          is_remote: isRemote ? true : null,
          skills: Array.isArray(preferences?.skills) ? preferences.skills : [],
          raw_latex: (rawLatex || "").trim() || null,
          fetch_live: overrideLive !== null ? overrideLive : fetchLive,
          limit: 20,
        });
        setScanResult(res);
      } catch (err) {
        showToast?.(`Hunt scan failed: ${err.message}`, "error");
      } finally {
        setIsScanning(false);
      }
    },
    [userId, query, roleType, experienceLevel, location, isRemote, preferences, rawLatex, fetchLive, showToast]
  );

  useEffect(() => {
    loadTracker();
    handleScan(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userId]);

  const handleAutoPrepareTop5 = async () => {
    setIsPreparing(true);
    try {
      let latexToUse = (rawLatex || "").trim();
      if (!latexToUse) {
        const sample = await fetchSampleResume();
        latexToUse = sample?.sample_latex ?? "";
        if (latexToUse) {
          onChangeRawLatex?.(latexToUse);
        }
      }

      const res = await autoPrepareTopJobs({
        user_id: userId,
        raw_latex: latexToUse,
        query: query.trim() || "",
        role_type: roleType || null,
        experience_level: experienceLevel || null,
        location: location.trim() || null,
        is_remote: isRemote ? true : null,
        skills: Array.isArray(preferences?.skills) ? preferences.skills : [],
        fetch_live: fetchLive,
        top_n: 5,
      });
      const prepared = res?.items || [];
      showToast?.(
        `Auto-prepared ${res?.prepared_count ?? prepared.length} tailored applications into your Tracker.`,
        "success"
      );
      await loadTracker();
      setActiveSubTab("tracker");
    } catch (err) {
      showToast?.(`Auto-Prepare failed: ${err.message}`, "error");
    } finally {
      setIsPreparing(false);
    }
  };

  const handleSaveScanJob = async (job) => {
    try {
      const score = normalizeScorePct(
        job.score_breakdown?.final_score ?? job.match_score
      );
      await createTrackerItem({
        user_id: userId,
        job_id: job.id,
        title: job.title,
        company: job.company,
        location: job.location || "Remote",
        is_remote: Boolean(job.is_remote),
        role_type: job.role_type || null,
        source: job.source || "scan",
        apply_url: job.apply_url || null,
        status: "saved",
        match_score_before: score,
        match_score_after: score,
      });
      await loadTracker();
      showToast?.(`Saved ${job.title} at ${job.company} to Tracker.`, "success");
    } catch (err) {
      showToast?.(`Could not save to tracker: ${err.message}`, "error");
    }
  };

  const handleStatusChange = async (itemId, newStatus) => {
    setTrackerItems((prev) =>
      prev.map((item) =>
        item.id === itemId ? { ...item, status: newStatus } : item
      )
    );
    try {
      await updateTrackerItem(itemId, { status: newStatus }, userId);
      showToast?.(`Updated application status to ${newStatus}.`, "success");
    } catch (err) {
      showToast?.(`Status update failed: ${err.message}`, "error");
      await loadTracker();
    }
  };

  const handleDeleteItem = async (itemId) => {
    setTrackerItems((prev) => prev.filter((item) => item.id !== itemId));
    try {
      await deleteTrackerItem(itemId, userId);
      showToast?.("Removed application from tracker.", "info");
    } catch (err) {
      showToast?.(`Delete failed: ${err.message}`, "error");
      await loadTracker();
    }
  };

  const handleCopy = async (text, key) => {
    try {
      await navigator.clipboard.writeText(text || "");
      setCopiedId(key);
      setTimeout(() => setCopiedId(null), 1800);
      showToast?.("Copied to clipboard.", "success");
    } catch {
      showToast?.("Clipboard unavailable.", "error");
    }
  };

  const scannedJobs = scanResult?.jobs || scanResult?.matches || [];
  const platformLinksRaw = scanResult?.hunt_links || scanResult?.platform_links || [];
  const platformLinks = Array.isArray(platformLinksRaw)
    ? platformLinksRaw
    : Object.entries(platformLinksRaw).map(([platform, url]) => ({
        platform,
        url,
      }));

  const filteredTracker =
    statusFilter === "all"
      ? trackerItems
      : trackerItems.filter((i) => i.status === statusFilter);

  const inputCls =
    "rounded-lg border border-zinc-300 dark:border-zinc-700/80 bg-white dark:bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:border-violet-500 focus:outline-none";

  return (
    <div className="flex flex-col lg:h-full gap-3 lg:overflow-hidden">
      {/* Top Hunt Control Panel */}
      <div className="shrink-0 rounded-xl border border-zinc-200 dark:border-zinc-800/90 bg-white dark:bg-zinc-900/70 p-3.5 space-y-3 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-violet-500/15 border border-violet-500/30">
              <Target className="h-4 w-4 text-violet-600 dark:text-violet-400" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                Auto-Hunt &amp; Application Tracker
              </h2>
              <p className="text-[11px] text-zinc-500 dark:text-zinc-400">
                Scan internships, batch-tailor top 5 LaTeX resumes &amp; track every stage
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            <button
              type="button"
              onClick={() => {
                setActiveSubTab("matches");
                handleScan();
              }}
              disabled={isScanning}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 dark:border-zinc-700 bg-zinc-50 dark:bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-800 dark:text-zinc-100 hover:border-violet-500/50 disabled:opacity-50 transition-colors"
            >
              {isScanning ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-violet-500" />
              ) : (
                <Zap className="h-3.5 w-3.5 text-amber-500" />
              )}
              <span>Scan &amp; Hunt Roles</span>
            </button>

            <button
              type="button"
              onClick={handleAutoPrepareTop5}
              disabled={isPreparing}
              className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 hover:bg-violet-500 px-3.5 py-1.5 text-xs font-medium text-white disabled:opacity-50 transition-colors shadow-sm"
            >
              {isPreparing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5" />
              )}
              <span>Auto-Prepare Top 5</span>
            </button>
          </div>
        </div>

        {/* Filters */}
        <div className="grid grid-cols-2 sm:grid-cols-6 gap-2 items-center">
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Role / keywords..."
            className={`${inputCls} col-span-2`}
          />
          <select
            value={roleType}
            onChange={(e) => setRoleType(e.target.value)}
            className={inputCls}
          >
            <option value="internship">Internship</option>
            <option value="full_time">Full-Time</option>
            <option value="contract">Contract</option>
            <option value="">Any Type</option>
          </select>
          <select
            value={experienceLevel}
            onChange={(e) => setExperienceLevel(e.target.value)}
            className={inputCls}
          >
            <option value="intern">Intern</option>
            <option value="junior">Junior</option>
            <option value="mid">Mid</option>
            <option value="">Any Level</option>
          </select>
          <input
            type="text"
            value={location}
            onChange={(e) => setLocation(e.target.value)}
            placeholder="City (e.g. Bengaluru)"
            className={inputCls}
          />
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setIsRemote((prev) => !prev)}
              className={`flex-1 rounded-lg border px-2 py-1.5 text-[11px] font-medium transition-colors ${
                isRemote
                  ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                  : "border-zinc-200 dark:border-zinc-700 bg-zinc-50 dark:bg-zinc-900 text-zinc-500"
              }`}
            >
              Remote
            </button>
            <button
              type="button"
              onClick={() => setFetchLive((prev) => !prev)}
              title="Fetch live zero-auth ATS feeds (Remotive, Arbeitnow, Greenhouse, Lever, Ashby)"
              className={`flex-1 rounded-lg border px-2 py-1.5 text-[11px] font-medium transition-colors ${
                fetchLive
                  ? "border-violet-500/40 bg-violet-500/15 text-violet-700 dark:text-violet-300"
                  : "border-zinc-200 dark:border-zinc-700 bg-zinc-50 dark:bg-zinc-900 text-zinc-500"
              }`}
            >
              Live ATS
            </button>
          </div>
        </div>

        {/* Safe Multi-Platform Browser Hunt Links */}
        <div className="rounded-lg border border-amber-500/25 bg-amber-500/5 dark:bg-amber-500/10 p-2.5 space-y-2">
          <div className="flex items-start gap-2 text-[11px] text-zinc-700 dark:text-zinc-300">
            <ShieldAlert className="h-4 w-4 text-amber-500 shrink-0 mt-0.5" />
            <div className="space-y-0.5">
              <div>
                <span className="font-semibold">Account-Safe Browser Deep Links:</span>{" "}
                {scanResult?.safety_notice ||
                  "JobSlash never stores platform passwords or runs LinkedIn login bots (which trigger anti-bot account bans). Click any board below to open pre-filtered searches directly in your own browser:"}
              </div>
              {scanResult?.live_sources_used?.length > 0 && (
                <div className="text-[10px] text-emerald-700 dark:text-emerald-300 font-medium">
                  Live ATS feeds fetched: {scanResult.live_jobs_fetched ?? 0} roles via{" "}
                  {scanResult.live_sources_used.join(", ")}
                </div>
              )}
              {scanResult?.live_fallback_reason && (
                <div className="text-[10px] text-zinc-500 dark:text-zinc-400">
                  Live feed note: {scanResult.live_fallback_reason}
                </div>
              )}
            </div>
          </div>
          {platformLinks.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {platformLinks.map((link, idx) => (
                <a
                  key={idx}
                  href={link.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={link.description || link.safety_note || ""}
                  className="inline-flex items-center gap-1 rounded-md border border-zinc-200 dark:border-zinc-700 bg-white dark:bg-zinc-900 px-2.5 py-1 text-[11px] font-medium text-zinc-800 dark:text-zinc-200 hover:border-violet-500/50 hover:text-violet-600 dark:hover:text-violet-300 transition-colors"
                >
                  <span>{link.platform || link.name || link.label}</span>
                  <ExternalLink className="h-3 w-3 opacity-70" />
                </a>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Sub-Tabs: Application Tracker vs Scanned Matches */}
      <div className="flex-1 flex flex-col rounded-xl border border-zinc-200 dark:border-zinc-800/90 bg-white dark:bg-zinc-900/70 overflow-hidden shadow-sm">
        <div className="flex items-center justify-between flex-wrap gap-2 border-b border-zinc-200 dark:border-zinc-800 px-3.5 py-2 bg-zinc-50/70 dark:bg-zinc-900/90">
          <div className="inline-flex rounded-lg border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-950 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setActiveSubTab("tracker")}
              className={`rounded-md px-3 py-1 font-medium transition-colors tabular-nums ${
                activeSubTab === "tracker"
                  ? "bg-violet-600 text-white"
                  : "text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200"
              }`}
            >
              Application Tracker ({trackerItems.length})
            </button>
            <button
              type="button"
              onClick={() => setActiveSubTab("matches")}
              className={`rounded-md px-3 py-1 font-medium transition-colors tabular-nums ${
                activeSubTab === "matches"
                  ? "bg-violet-600 text-white"
                  : "text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200"
              }`}
            >
              Scanned Matches ({scannedJobs.length})
            </button>
          </div>

          {activeSubTab === "tracker" && (
            <div className="flex items-center gap-1 overflow-x-auto">
              {["all", ...TRACKER_STATUSES].map((st) => (
                <button
                  key={st}
                  type="button"
                  onClick={() => setStatusFilter(st)}
                  className={`rounded-full px-2.5 py-0.5 text-[10px] font-medium capitalize transition-colors ${
                    statusFilter === st
                      ? "bg-zinc-900 dark:bg-zinc-100 text-white dark:text-zinc-900"
                      : "bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200"
                  }`}
                >
                  {st}
                </button>
              ))}
            </div>
          )}
        </div>

        {/* List Body */}
        <div className="flex-1 overflow-y-auto p-3.5 space-y-2.5">
          {activeSubTab === "tracker" ? (
            isLoadingTracker ? (
              <div className="py-10 text-center text-xs text-zinc-500">
                Loading application tracker...
              </div>
            ) : filteredTracker.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-12 text-center space-y-2">
                <Target className="h-7 w-7 text-zinc-400 dark:text-zinc-600" />
                <h3 className="text-sm font-medium text-zinc-700 dark:text-zinc-300">
                  No applications tracked yet
                </h3>
                <p className="text-xs text-zinc-500 max-w-sm">
                  Click <strong>Auto-Prepare Top 5</strong> above to batch-tailor LaTeX resumes &amp; cover notes for top matches, or save roles from Scanned Matches.
                </p>
              </div>
            ) : (
              filteredTracker.map((item) => {
                const isExpanded = expandedItemId === item.id;
                const score = normalizeScorePct(
                  item.match_score_after ?? item.match_score_before ?? item.match_score
                );
                const tex = item.restored_latex || item.tailored_latex || "";
                return (
                  <div
                    key={item.id}
                    className="rounded-xl border border-zinc-200 dark:border-zinc-800 bg-zinc-50/50 dark:bg-zinc-950/60 p-3 space-y-2.5"
                  >
                    <div className="flex items-start justify-between gap-2.5 flex-wrap">
                      <div className="min-w-0 space-y-0.5">
                        <div className="flex items-center gap-2 flex-wrap">
                          <h4 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                            {item.title}
                          </h4>
                          <span
                            className={`rounded-full border px-2 py-0.5 text-[10px] font-medium capitalize ${
                              STATUS_BADGE_CLS[item.status] || STATUS_BADGE_CLS.saved
                            }`}
                          >
                            {item.status}
                          </span>
                          {score !== null && (
                            <span className="font-mono text-[11px] font-semibold text-emerald-600 dark:text-emerald-400 tabular-nums">
                              {score.toFixed(0)}% ATS
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-3 text-xs text-zinc-500 dark:text-zinc-400">
                          <span className="font-medium text-zinc-700 dark:text-zinc-300">
                            {item.company}
                          </span>
                          {item.location && (
                            <span className="inline-flex items-center gap-1">
                              <MapPin className="h-3 w-3" />
                              {item.location}
                            </span>
                          )}
                        </div>
                      </div>

                      <div className="flex items-center gap-1.5 flex-wrap">
                        <select
                          value={item.status}
                          onChange={(e) => handleStatusChange(item.id, e.target.value)}
                          aria-label="Application status"
                          className="rounded-lg border border-zinc-200 dark:border-zinc-700 bg-white dark:bg-zinc-900 px-2 py-1 text-[11px] font-medium text-zinc-700 dark:text-zinc-200 focus:border-violet-500 focus:outline-none capitalize"
                        >
                          {TRACKER_STATUSES.map((st) => (
                            <option key={st} value={st}>
                              {st}
                            </option>
                          ))}
                        </select>

                        {(tex || item.cover_note) && (
                          <button
                            type="button"
                            onClick={() =>
                              setExpandedItemId(isExpanded ? null : item.id)
                            }
                            className="inline-flex items-center gap-1 rounded-lg border border-zinc-200 dark:border-zinc-700 bg-white dark:bg-zinc-900 px-2.5 py-1 text-[11px] font-medium text-zinc-700 dark:text-zinc-200 hover:border-violet-500/50 transition-colors"
                          >
                            <FileCode2 className="h-3 w-3 text-violet-500" />
                            <span>Package</span>
                            {isExpanded ? (
                              <ChevronUp className="h-3 w-3" />
                            ) : (
                              <ChevronDown className="h-3 w-3" />
                            )}
                          </button>
                        )}

                        {item.apply_url && (
                          <a
                            href={item.apply_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 rounded-lg bg-violet-600 hover:bg-violet-500 px-2.5 py-1 text-[11px] font-medium text-white transition-colors"
                          >
                            <span>Apply</span>
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        )}

                        <button
                          type="button"
                          onClick={() => handleDeleteItem(item.id)}
                          title="Delete from tracker"
                          className="rounded-lg border border-zinc-200 dark:border-zinc-700 bg-white dark:bg-zinc-900 p-1.5 text-zinc-400 hover:border-rose-500/40 hover:text-rose-500 transition-colors"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>

                    {isExpanded && (
                      <div className="pt-2 border-t border-zinc-200 dark:border-zinc-800 space-y-2.5">
                        {item.cover_note && (
                          <div className="rounded-lg border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900 p-2.5 space-y-1">
                            <div className="flex items-center justify-between">
                              <span className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                                Tailored Cover Note
                              </span>
                              <button
                                type="button"
                                onClick={() =>
                                  handleCopy(item.cover_note, `note-${item.id}`)
                                }
                                className="inline-flex items-center gap-1 text-[11px] text-violet-600 dark:text-violet-400"
                              >
                                {copiedId === `note-${item.id}` ? (
                                  <Check className="h-3 w-3" />
                                ) : (
                                  <Copy className="h-3 w-3" />
                                )}
                                <span>Copy</span>
                              </button>
                            </div>
                            <p className="text-xs text-zinc-700 dark:text-zinc-300 whitespace-pre-wrap">
                              {item.cover_note}
                            </p>
                          </div>
                        )}

                        {tex && (
                          <div className="rounded-lg border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900 p-2.5 space-y-1.5">
                            <div className="flex items-center justify-between flex-wrap gap-1.5">
                              <span className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                                Tailored LaTeX
                              </span>
                              <div className="flex items-center gap-1.5">
                                <button
                                  type="button"
                                  onClick={() => handleCopy(tex, `tex-${item.id}`)}
                                  className="inline-flex items-center gap-1 rounded border border-zinc-200 dark:border-zinc-700 px-2 py-0.5 text-[10px] text-zinc-700 dark:text-zinc-300"
                                >
                                  {copiedId === `tex-${item.id}` ? (
                                    <Check className="h-3 w-3 text-emerald-500" />
                                  ) : (
                                    <Copy className="h-3 w-3" />
                                  )}
                                  <span>Copy</span>
                                </button>
                                <button
                                  type="button"
                                  onClick={() =>
                                    downloadTex(
                                      item.tailored_latex || tex,
                                      `${item.company}_anon.tex`.replace(/\s+/g, "_")
                                    )
                                  }
                                  className="inline-flex items-center gap-1 rounded border border-zinc-200 dark:border-zinc-700 px-2 py-0.5 text-[10px] text-zinc-700 dark:text-zinc-300"
                                >
                                  <Download className="h-3 w-3" />
                                  <span>.tex (Anon)</span>
                                </button>
                                {item.restored_latex && (
                                  <button
                                    type="button"
                                    onClick={() =>
                                      downloadTex(
                                        item.restored_latex,
                                        `${item.company}_restored.tex`.replace(/\s+/g, "_")
                                      )
                                    }
                                    className="inline-flex items-center gap-1 rounded bg-violet-600 px-2 py-0.5 text-[10px] text-white"
                                  >
                                    <Download className="h-3 w-3" />
                                    <span>.tex (Restored)</span>
                                  </button>
                                )}
                              </div>
                            </div>
                            <pre className="max-h-44 overflow-y-auto font-mono text-[10px] text-zinc-700 dark:text-zinc-300 whitespace-pre-wrap">
                              {tex}
                            </pre>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })
            )
          ) : scannedJobs.length === 0 ? (
            <div className="py-10 text-center text-xs text-zinc-500">
              No scanned matches yet — adjust filters and click Scan &amp; Hunt Roles.
            </div>
          ) : (
            scannedJobs.map((job, idx) => {
              const score = normalizeScorePct(
                job.score_breakdown?.final_score ?? job.match_score
              );
              return (
                <div
                  key={job.id || idx}
                  className="rounded-xl border border-zinc-200 dark:border-zinc-800 bg-zinc-50/50 dark:bg-zinc-950/60 p-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5"
                >
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <h4 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                        {job.title}
                      </h4>
                      {score !== null && (
                        <span className="rounded bg-emerald-500/15 border border-emerald-500/30 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-emerald-700 dark:text-emerald-300 tabular-nums">
                          {score.toFixed(1)}%
                        </span>
                      )}
                      {job.is_remote && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/10 px-2 py-0.5 text-[10px] text-emerald-600 dark:text-emerald-300">
                          <Globe className="h-2.5 w-2.5" />
                          Remote
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-3 text-xs text-zinc-500 dark:text-zinc-400 flex-wrap">
                      <span className="font-medium text-zinc-700 dark:text-zinc-300">
                        {job.company}
                      </span>
                      <span>{job.location || "Flexible"}</span>
                      {job.source && (
                        <span className="font-mono text-[10px]">via {job.source}</span>
                      )}
                    </div>
                  </div>

                  <div className="flex items-center gap-1.5 shrink-0 flex-wrap">
                    <button
                      type="button"
                      onClick={() => handleSaveScanJob(job)}
                      className="inline-flex items-center gap-1 rounded-lg border border-zinc-200 dark:border-zinc-700 bg-white dark:bg-zinc-900 px-2.5 py-1.5 text-[11px] font-medium text-zinc-700 dark:text-zinc-200 hover:border-emerald-500/50 transition-colors"
                    >
                      <BookmarkPlus className="h-3.5 w-3.5 text-emerald-500" />
                      <span>Track</span>
                    </button>
                    {onTailorJob && (
                      <button
                        type="button"
                        onClick={() => onTailorJob(job)}
                        className="inline-flex items-center gap-1 rounded-lg border border-zinc-200 dark:border-zinc-700 bg-white dark:bg-zinc-900 px-2.5 py-1.5 text-[11px] font-medium text-zinc-700 dark:text-zinc-200 hover:border-violet-500/50 transition-colors"
                      >
                        <FileCode2 className="h-3.5 w-3.5 text-violet-500" />
                        <span>Tailor</span>
                      </button>
                    )}
                    {job.apply_url && (
                      <a
                        href={job.apply_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded-lg bg-violet-600 hover:bg-violet-500 px-3 py-1.5 text-[11px] font-medium text-white transition-colors"
                      >
                        <span>Apply</span>
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
