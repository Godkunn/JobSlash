import React, { useState, useEffect, useMemo } from "react";
import {
  ShieldCheck,
  Sparkles,
  FileCode2,
  Copy,
  Download,
  Check,
  Wand2,
  Brain,
  Lock,
  Eye,
  EyeOff,
  AlertCircle,
  BookmarkPlus,
  Loader2,
  ArrowRight,
  FileText,
  MessageSquareText,
} from "lucide-react";
import {
  fetchSampleResume,
  stripResumePii,
  refineResumeForJob,
} from "../lib/api.js";

function downloadTexFile(content, filename) {
  const blob = new Blob([content || ""], { type: "application/x-tex;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

function normalizeScore(val) {
  const num = Number(val ?? 0);
  if (Number.isNaN(num)) return 0;
  const pct = num <= 1 && num > 0 ? num * 100 : num;
  return Math.min(100, Math.max(0, pct));
}

export default function ResumeStudio({
  userId,
  jobs = [],
  selectedJob = null,
  onSelectJob,
  rawLatex,
  onChangeRawLatex,
  onSyncSkillsToMemory,
  onSaveToTracker,
  showToast,
}) {
  const [stripPreview, setStripPreview] = useState(null);
  const [isStripping, setIsStripping] = useState(false);
  const [isLoadingSample, setIsLoadingSample] = useState(false);

  const [targetMode, setTargetMode] = useState(selectedJob ? "job" : jobs.length > 0 ? "job" : "custom");
  const [selectedJobId, setSelectedJobId] = useState(selectedJob?.id || jobs[0]?.id || "");
  const [customTitle, setCustomTitle] = useState("Backend Engineering Intern");
  const [customCompany, setCustomCompany] = useState("Target Tech Co");
  const [customJd, setCustomJd] = useState(
    "Looking for a Backend Intern proficient in Python, FastAPI, PostgreSQL, Docker, REST APIs, and Redis. Bonus: pgvector, CI/CD, and async microservices."
  );

  const [isRefining, setIsRefining] = useState(false);
  const [refineResult, setRefineResult] = useState(null);
  const [privacyViewTab, setPrivacyViewTab] = useState("sanitized");
  const [outputTab, setOutputTab] = useState("latex");
  const [includeLocalHeader, setIncludeLocalHeader] = useState(false);
  const [copiedKey, setCopiedKey] = useState(null);
  const [isSyncingMemory, setIsSyncingMemory] = useState(false);

  useEffect(() => {
    if (selectedJob?.id) {
      setTargetMode("job");
      setSelectedJobId(selectedJob.id);
    } else if (!selectedJobId && jobs.length > 0) {
      setSelectedJobId(jobs[0].id);
    }
  }, [selectedJob, jobs, selectedJobId]);

  const activeJob = useMemo(
    () => jobs.find((j) => j.id === selectedJobId) || selectedJob || null,
    [jobs, selectedJobId, selectedJob]
  );

  useEffect(() => {
    const trimmed = (rawLatex || "").trim();
    if (!trimmed) {
      setStripPreview(null);
      return;
    }

    const timer = setTimeout(async () => {
      setIsStripping(true);
      try {
        const res = await stripResumePii(trimmed);
        setStripPreview(res);
      } catch {
        // non-blocking preview error
      } finally {
        setIsStripping(false);
      }
    }, 350);

    return () => clearTimeout(timer);
  }, [rawLatex]);

  const handleLoadSample = async () => {
    setIsLoadingSample(true);
    try {
      const data = await fetchSampleResume();
      const sample = data?.sample_latex ?? "";
      if (sample) {
        onChangeRawLatex(sample);
        setRefineResult(null);
        showToast?.(
          data?.note || "Loaded sample LaTeX resume with synthetic PII header.",
          "success"
        );
      }
    } catch (err) {
      showToast?.(`Could not load sample LaTeX: ${err.message}`, "error");
    } finally {
      setIsLoadingSample(false);
    }
  };

  const handleRefine = async () => {
    const trimmed = (rawLatex || "").trim();
    if (!trimmed) {
      showToast?.("Paste your LaTeX resume or click Load Sample LaTeX first.", "error");
      return;
    }

    setIsRefining(true);
    try {
      const payload = {
        user_id: userId,
        raw_latex: trimmed,
      };
      if (targetMode === "job" && activeJob) {
        payload.job_id = activeJob.id;
        payload.job_title = activeJob.title;
        payload.company = activeJob.company;
        payload.job_description = activeJob.description || `${activeJob.title} at ${activeJob.company}`;
        payload.job_skills = activeJob.skills || [];
      } else {
        payload.job_title = customTitle;
        payload.company = customCompany;
        payload.job_description = customJd;
      }

      const res = await refineResumeForJob(payload);
      setRefineResult(res);
      if (res?.stripped_items || res?.sanitized_latex) {
        setStripPreview((prev) => ({
          ...prev,
          sanitized_latex: res.sanitized_latex ?? prev?.sanitized_latex,
          preserved_header: res.preserved_header ?? prev?.preserved_header,
          stripped_items: res.stripped_items ?? prev?.stripped_items,
          extracted_skills: res.extracted_skills ?? prev?.extracted_skills,
        }));
      }
      setOutputTab("latex");
      showToast?.("LaTeX resume tailored with zero PII sent to AI.", "success");
    } catch (err) {
      showToast?.(`Refinement failed: ${err.message}`, "error");
    } finally {
      setIsRefining(false);
    }
  };

  const handleCopy = async (text, key) => {
    try {
      await navigator.clipboard.writeText(text || "");
      setCopiedKey(key);
      setTimeout(() => setCopiedKey(null), 1800);
      showToast?.("Copied to clipboard.", "success");
    } catch {
      showToast?.("Clipboard unavailable in this browser context.", "error");
    }
  };

  const handleSyncSkills = async () => {
    const skills =
      refineResult?.extracted_skills ||
      stripPreview?.extracted_skills ||
      [];
    if (skills.length === 0) {
      showToast?.("No skills detected yet — paste LaTeX or load sample first.", "info");
      return;
    }
    setIsSyncingMemory(true);
    try {
      await onSyncSkillsToMemory?.({
        skills,
        target_roles: stripPreview?.target_roles || [],
        experience_level: stripPreview?.experience_level || null,
      });
    } finally {
      setIsSyncingMemory(false);
    }
  };

  const strippedCounts = stripPreview?.stripped_items || {};
  const strippedEntries = Object.entries(strippedCounts).filter(
    ([, v]) => (typeof v === "number" ? v > 0 : Array.isArray(v) ? v.length > 0 : Boolean(v))
  );
  const extractedSkills =
    refineResult?.extracted_skills || stripPreview?.extracted_skills || [];

  const scoreBefore = normalizeScore(refineResult?.match_score_before);
  const scoreAfter = normalizeScore(refineResult?.match_score_after);
  const scoreDelta = Math.max(0, scoreAfter - scoreBefore);

  const displayedLatex = includeLocalHeader
    ? refineResult?.restored_latex || refineResult?.tailored_latex || ""
    : refineResult?.tailored_latex || refineResult?.sanitized_latex || "";

  const matchedKw = Array.isArray(refineResult?.matched_keywords)
    ? refineResult.matched_keywords
    : [];
  const missingKw = Array.isArray(refineResult?.missing_keywords)
    ? refineResult.missing_keywords
    : [];
  const screeningItems = Array.isArray(refineResult?.screening_answers)
    ? refineResult.screening_answers
    : refineResult?.screening_answers && typeof refineResult.screening_answers === "object"
    ? Object.entries(refineResult.screening_answers).map(([question, answer]) => ({
        question,
        answer,
      }))
    : [];

  return (
    <div className="flex flex-col lg:h-full gap-3 lg:overflow-hidden">
      {/* Top Privacy Stripper Banner */}
      <div className="shrink-0 rounded-xl border border-emerald-500/25 bg-emerald-500/5 dark:bg-emerald-500/10 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-emerald-500/15 border border-emerald-500/30">
            <ShieldCheck className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-xs font-semibold text-zinc-900 dark:text-zinc-100">
                Privacy-First LaTeX Engine
              </span>
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 border border-emerald-500/30 px-2 py-0.5 text-[10px] font-medium text-emerald-700 dark:text-emerald-300">
                <Lock className="h-2.5 w-2.5" />
                <span>PII stripped before LLM</span>
              </span>
            </div>
            <p className="text-[11px] text-zinc-500 dark:text-zinc-400 truncate">
              Name, header block, phone, email, LinkedIn &amp; GitHub links stay local and are never sent to external AI.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {extractedSkills.length > 0 && (
            <button
              type="button"
              onClick={handleSyncSkills}
              disabled={isSyncingMemory}
              className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/35 bg-white dark:bg-zinc-900 px-2.5 py-1.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-300 hover:bg-emerald-500/10 disabled:opacity-50 transition-colors"
            >
              <Brain className="h-3.5 w-3.5" />
              <span>Sync Skills to Memory ({extractedSkills.length})</span>
            </button>
          )}
          <button
            type="button"
            onClick={handleLoadSample}
            disabled={isLoadingSample}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 dark:border-zinc-700 bg-white dark:bg-zinc-900 px-2.5 py-1.5 text-[11px] font-medium text-zinc-700 dark:text-zinc-200 hover:border-violet-500/50 hover:text-violet-600 dark:hover:text-violet-300 disabled:opacity-50 transition-colors"
          >
            {isLoadingSample ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <FileCode2 className="h-3.5 w-3.5 text-violet-500 dark:text-violet-400" />
            )}
            <span>Load Sample LaTeX</span>
          </button>
        </div>
      </div>

      {/* Main Two-Column Studio */}
      <div className="flex-1 grid grid-cols-1 lg:grid-cols-12 gap-3 lg:overflow-hidden">
        {/* Left: Raw LaTeX + Live PII Stripper Preview */}
        <section className="lg:col-span-5 flex flex-col rounded-xl border border-zinc-200 dark:border-zinc-800/90 bg-white dark:bg-zinc-900/70 overflow-hidden shadow-sm">
          <div className="flex items-center justify-between border-b border-zinc-200 dark:border-zinc-800 px-3.5 py-2.5 bg-zinc-50/70 dark:bg-zinc-900/90">
            <div className="flex items-center gap-2">
              <FileCode2 className="h-4 w-4 text-violet-500 dark:text-violet-400" />
              <h2 className="text-xs font-semibold text-zinc-900 dark:text-zinc-100">
                Your LaTeX Resume
              </h2>
            </div>
            <span className="text-[10px] font-mono text-zinc-400 tabular-nums">
              {(rawLatex || "").length} chars
            </span>
          </div>

          <div className="flex-1 flex flex-col p-3 gap-3 lg:overflow-y-auto">
            <textarea
              value={rawLatex}
              onChange={(e) => onChangeRawLatex(e.target.value)}
              rows={9}
              placeholder="Paste your Overleaf / LaTeX resume code here (from \documentclass to \end{document})..."
              className="w-full min-h-[190px] flex-1 rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-50 dark:bg-zinc-950 p-3 font-mono text-[11px] leading-relaxed text-zinc-800 dark:text-zinc-200 placeholder-zinc-400 dark:placeholder-zinc-600 focus:border-violet-500 focus:outline-none focus:ring-1 focus:ring-violet-500 resize-y"
            />

            {/* Live PII Stripper Preview */}
            <div className="rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-50/70 dark:bg-zinc-950/70 p-3 space-y-2.5">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div className="flex items-center gap-1.5">
                  {isStripping ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-violet-500" />
                  ) : (
                    <Lock className="h-3.5 w-3.5 text-emerald-500 dark:text-emerald-400" />
                  )}
                  <span className="text-[11px] font-semibold text-zinc-800 dark:text-zinc-200">
                    Live PII Redaction Preview
                  </span>
                </div>
                <div className="inline-flex rounded-md border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900 p-0.5 text-[10px]">
                  <button
                    type="button"
                    onClick={() => setPrivacyViewTab("sanitized")}
                    className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-medium transition-colors ${
                      privacyViewTab === "sanitized"
                        ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                        : "text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200"
                    }`}
                  >
                    <EyeOff className="h-2.5 w-2.5" />
                    <span>Sent to AI</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setPrivacyViewTab("header")}
                    className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-medium transition-colors ${
                      privacyViewTab === "header"
                        ? "bg-violet-500/15 text-violet-700 dark:text-violet-300"
                        : "text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200"
                    }`}
                  >
                    <Eye className="h-2.5 w-2.5" />
                    <span>Kept Local</span>
                  </button>
                </div>
              </div>

              {stripPreview ? (
                <>
                  <div className="flex flex-wrap gap-1.5">
                    {strippedEntries.length > 0 ? (
                      strippedEntries.map(([key, val]) => (
                        <span
                          key={key}
                          className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-mono text-emerald-700 dark:text-emerald-300"
                        >
                          {key}: {Array.isArray(val) ? val.length : String(val)}
                        </span>
                      ))
                    ) : (
                      <span className="text-[10px] text-zinc-500">
                        No PII tokens detected in current snippet.
                      </span>
                    )}
                  </div>

                  <pre className="max-h-36 overflow-y-auto rounded-md border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900 p-2.5 font-mono text-[10px] text-zinc-600 dark:text-zinc-300 whitespace-pre-wrap">
                    {privacyViewTab === "sanitized"
                      ? stripPreview.sanitized_latex || "(empty)"
                      : stripPreview.preserved_header || "(no private header block extracted)"}
                  </pre>
                </>
              ) : (
                <p className="text-[11px] text-zinc-500">
                  Paste LaTeX above or click <strong>Load Sample LaTeX</strong> to inspect what personal info is scrubbed before AI sees it.
                </p>
              )}
            </div>
          </div>
        </section>

        {/* Right: Target JD + Tailored Output */}
        <section className="lg:col-span-7 flex flex-col rounded-xl border border-zinc-200 dark:border-zinc-800/90 bg-white dark:bg-zinc-900/70 overflow-hidden shadow-sm">
          {/* Target Selector Header */}
          <div className="border-b border-zinc-200 dark:border-zinc-800 p-3.5 bg-zinc-50/70 dark:bg-zinc-900/90 space-y-2.5">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-violet-500 dark:text-violet-400" />
                <h2 className="text-xs font-semibold text-zinc-900 dark:text-zinc-100">
                  Target Role &amp; AI LaTeX Upgrade
                </h2>
              </div>

              <div className="inline-flex rounded-lg border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-950 p-0.5 text-[11px]">
                <button
                  type="button"
                  onClick={() => setTargetMode("job")}
                  className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                    targetMode === "job"
                      ? "bg-violet-600 text-white"
                      : "text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-200"
                  }`}
                >
                  Pick Indexed Job
                </button>
                <button
                  type="button"
                  onClick={() => setTargetMode("custom")}
                  className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                    targetMode === "custom"
                      ? "bg-violet-600 text-white"
                      : "text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-200"
                  }`}
                >
                  Paste Custom JD
                </button>
              </div>
            </div>

            {targetMode === "job" ? (
              <div className="flex flex-col sm:flex-row gap-2">
                <select
                  value={selectedJobId}
                  onChange={(e) => {
                    setSelectedJobId(e.target.value);
                    const found = jobs.find((j) => j.id === e.target.value);
                    if (found) onSelectJob?.(found);
                  }}
                  className="flex-1 min-w-0 rounded-lg border border-zinc-300 dark:border-zinc-700/80 bg-white dark:bg-zinc-950 px-3 py-2 text-xs text-zinc-900 dark:text-zinc-100 focus:border-violet-500 focus:outline-none"
                >
                  {jobs.length === 0 ? (
                    <option value="">No jobs loaded — switch to Paste Custom JD</option>
                  ) : (
                    jobs.map((j) => (
                      <option key={j.id} value={j.id}>
                        {j.title} — {j.company} ({j.location || "Remote"})
                      </option>
                    ))
                  )}
                </select>
                <button
                  type="button"
                  onClick={handleRefine}
                  disabled={isRefining || !rawLatex?.trim()}
                  className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-violet-600 hover:bg-violet-500 px-4 py-2 text-xs font-medium text-white disabled:opacity-50 transition-colors shadow-sm shrink-0"
                >
                  {isRefining ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Wand2 className="h-3.5 w-3.5" />
                  )}
                  <span>Auto-Upgrade LaTeX</span>
                </button>
              </div>
            ) : (
              <div className="space-y-2">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <input
                    type="text"
                    value={customTitle}
                    onChange={(e) => setCustomTitle(e.target.value)}
                    placeholder="Role Title (e.g. Backend Intern)"
                    className="rounded-lg border border-zinc-300 dark:border-zinc-700/80 bg-white dark:bg-zinc-950 px-3 py-1.5 text-xs text-zinc-900 dark:text-zinc-100 focus:border-violet-500 focus:outline-none"
                  />
                  <input
                    type="text"
                    value={customCompany}
                    onChange={(e) => setCustomCompany(e.target.value)}
                    placeholder="Company Name"
                    className="rounded-lg border border-zinc-300 dark:border-zinc-700/80 bg-white dark:bg-zinc-950 px-3 py-1.5 text-xs text-zinc-900 dark:text-zinc-100 focus:border-violet-500 focus:outline-none"
                  />
                </div>
                <div className="flex flex-col sm:flex-row gap-2">
                  <textarea
                    rows={2}
                    value={customJd}
                    onChange={(e) => setCustomJd(e.target.value)}
                    placeholder="Paste job description & required skills..."
                    className="flex-1 rounded-lg border border-zinc-300 dark:border-zinc-700/80 bg-white dark:bg-zinc-950 px-3 py-1.5 text-xs text-zinc-900 dark:text-zinc-100 focus:border-violet-500 focus:outline-none"
                  />
                  <button
                    type="button"
                    onClick={handleRefine}
                    disabled={isRefining || !rawLatex?.trim()}
                    className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-violet-600 hover:bg-violet-500 px-4 py-2 text-xs font-medium text-white disabled:opacity-50 transition-colors shadow-sm shrink-0"
                  >
                    {isRefining ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Wand2 className="h-3.5 w-3.5" />
                    )}
                    <span>Auto-Upgrade LaTeX</span>
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Output Body */}
          <div className="flex-1 overflow-y-auto p-3.5 space-y-3.5">
            {!refineResult ? (
              <div className="flex flex-col items-center justify-center h-full text-center py-10 px-4 space-y-2.5">
                <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-violet-500/10 border border-violet-500/25 text-violet-600 dark:text-violet-400">
                  <Wand2 className="h-5 w-5" />
                </div>
                <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                  Tailor your LaTeX resume in 1 click
                </h3>
                <p className="text-xs text-zinc-500 max-w-sm leading-relaxed">
                  Click <strong>Auto-Upgrade LaTeX</strong> to compute your ATS keyword score before/after, upgrade summary &amp; bullets cleanly in LaTeX, and draft a tailored cover note.
                </p>
              </div>
            ) : (
              <>
                {/* ATS Before -> After Card */}
                <div className="rounded-xl border border-zinc-200 dark:border-zinc-800 bg-zinc-50/70 dark:bg-zinc-950/70 p-3.5 space-y-3">
                  <div className="flex items-center justify-between flex-wrap gap-2">
                    <div className="flex items-center gap-2.5">
                      <span className="text-xs font-semibold text-zinc-800 dark:text-zinc-200">
                        ATS Match Score
                      </span>
                      <div className="inline-flex items-center gap-1.5 font-mono text-sm font-bold tabular-nums">
                        <span className="text-zinc-500 dark:text-zinc-400">
                          {scoreBefore.toFixed(0)}%
                        </span>
                        <ArrowRight className="h-3.5 w-3.5 text-zinc-400" />
                        <span className="text-emerald-600 dark:text-emerald-400">
                          {scoreAfter.toFixed(0)}%
                        </span>
                      </div>
                      {scoreDelta > 0 && (
                        <span className="rounded-full bg-emerald-500/15 border border-emerald-500/30 px-2 py-0.5 text-[10px] font-mono font-semibold text-emerald-700 dark:text-emerald-300 tabular-nums">
                          +{scoreDelta.toFixed(0)}% ATS boost
                        </span>
                      )}
                    </div>

                    {onSaveToTracker && (
                      <button
                        type="button"
                        onClick={() =>
                          onSaveToTracker({
                            job_id: targetMode === "job" ? activeJob?.id : null,
                            title:
                              targetMode === "job"
                                ? activeJob?.title || customTitle
                                : customTitle,
                            company:
                              targetMode === "job"
                                ? activeJob?.company || customCompany
                                : customCompany,
                            location:
                              targetMode === "job"
                                ? activeJob?.location || "Remote"
                                : "Remote",
                            is_remote:
                              targetMode === "job" ? Boolean(activeJob?.is_remote) : true,
                            role_type:
                              targetMode === "job" ? activeJob?.role_type || null : null,
                            source:
                              targetMode === "job" ? activeJob?.source || "manual" : "manual",
                            apply_url:
                              targetMode === "job" ? activeJob?.apply_url : null,
                            status: "tailored",
                            match_score_before: scoreBefore,
                            match_score_after: scoreAfter,
                            matched_keywords: matchedKw,
                            missing_keywords: missingKw,
                            tailored_latex: refineResult.tailored_latex || "",
                            restored_latex: refineResult.restored_latex || "",
                            cover_note: refineResult.cover_note || "",
                            screening_answers: screeningItems,
                          })
                        }
                        className="inline-flex items-center gap-1 rounded-lg border border-violet-500/35 bg-violet-500/10 px-2.5 py-1 text-[11px] font-medium text-violet-700 dark:text-violet-300 hover:bg-violet-500/20 transition-colors"
                      >
                        <BookmarkPlus className="h-3.5 w-3.5" />
                        <span>Save Tailored to Tracker</span>
                      </button>
                    )}
                  </div>

                  {/* Keywords */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-[11px]">
                    <div>
                      <span className="block text-[10px] uppercase tracking-wider text-emerald-600 dark:text-emerald-400 font-semibold mb-1">
                        Matched Keywords ({matchedKw.length})
                      </span>
                      <div className="flex flex-wrap gap-1">
                        {matchedKw.length > 0 ? (
                          matchedKw.map((kw) => (
                            <span
                              key={kw}
                              className="rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] text-emerald-700 dark:text-emerald-300"
                            >
                              {kw}
                            </span>
                          ))
                        ) : (
                          <span className="text-zinc-400">None</span>
                        )}
                      </div>
                    </div>

                    <div>
                      <span className="block text-[10px] uppercase tracking-wider text-amber-600 dark:text-amber-400 font-semibold mb-1">
                        Missing / Gaps ({missingKw.length})
                      </span>
                      <div className="flex flex-wrap gap-1">
                        {missingKw.length > 0 ? (
                          missingKw.map((kw) => (
                            <span
                              key={kw}
                              className="inline-flex items-center gap-0.5 rounded border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 text-[10px] text-amber-700 dark:text-amber-300"
                            >
                              <AlertCircle className="h-2.5 w-2.5" />
                              {kw}
                            </span>
                          ))
                        ) : (
                          <span className="text-emerald-600 dark:text-emerald-400">
                            All key JD terms covered
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                </div>

                {/* Output Tabs */}
                <div className="flex items-center justify-between flex-wrap gap-2">
                  <div className="inline-flex rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-50 dark:bg-zinc-950 p-0.5 text-[11px]">
                    <button
                      type="button"
                      onClick={() => setOutputTab("latex")}
                      className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition-colors ${
                        outputTab === "latex"
                          ? "bg-white dark:bg-zinc-800 text-zinc-900 dark:text-white shadow-sm"
                          : "text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200"
                      }`}
                    >
                      <FileCode2 className="h-3 w-3" />
                      <span>Tailored LaTeX</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setOutputTab("cover")}
                      className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition-colors ${
                        outputTab === "cover"
                          ? "bg-white dark:bg-zinc-800 text-zinc-900 dark:text-white shadow-sm"
                          : "text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200"
                      }`}
                    >
                      <FileText className="h-3 w-3" />
                      <span>Cover Note</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setOutputTab("qa")}
                      className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition-colors ${
                        outputTab === "qa"
                          ? "bg-white dark:bg-zinc-800 text-zinc-900 dark:text-white shadow-sm"
                          : "text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200"
                      }`}
                    >
                      <MessageSquareText className="h-3 w-3" />
                      <span>Screening Q&amp;A ({screeningItems.length})</span>
                    </button>
                  </div>

                  {outputTab === "latex" && (
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <button
                        type="button"
                        onClick={() => setIncludeLocalHeader((prev) => !prev)}
                        className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[10px] font-medium transition-colors ${
                          includeLocalHeader
                            ? "border-violet-500/40 bg-violet-500/10 text-violet-700 dark:text-violet-300"
                            : "border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
                        }`}
                      >
                        <Lock className="h-2.5 w-2.5" />
                        <span>
                          {includeLocalHeader
                            ? "Mode: Local Header Restored"
                            : "Mode: Anonymized (No PII)"}
                        </span>
                      </button>

                      <button
                        type="button"
                        onClick={() => handleCopy(displayedLatex, "latex")}
                        className="inline-flex items-center gap-1 rounded-lg border border-zinc-200 dark:border-zinc-700 bg-white dark:bg-zinc-800 px-2 py-1 text-[11px] font-medium text-zinc-700 dark:text-zinc-200 hover:border-violet-500/50 transition-colors"
                      >
                        {copiedKey === "latex" ? (
                          <Check className="h-3 w-3 text-emerald-500" />
                        ) : (
                          <Copy className="h-3 w-3" />
                        )}
                        <span>Copy</span>
                      </button>

                      <button
                        type="button"
                        onClick={() =>
                          downloadTexFile(
                            refineResult?.tailored_latex || displayedLatex,
                            "resume_anonymized.tex"
                          )
                        }
                        className="inline-flex items-center gap-1 rounded-lg border border-zinc-200 dark:border-zinc-700 bg-white dark:bg-zinc-800 px-2 py-1 text-[11px] font-medium text-zinc-700 dark:text-zinc-200 hover:border-emerald-500/50 transition-colors"
                      >
                        <Download className="h-3 w-3 text-emerald-500" />
                        <span>.tex (Anon)</span>
                      </button>

                      <button
                        type="button"
                        onClick={() =>
                          downloadTexFile(
                            refineResult?.restored_latex || displayedLatex,
                            "resume_restored.tex"
                          )
                        }
                        className="inline-flex items-center gap-1 rounded-lg bg-violet-600 hover:bg-violet-500 px-2.5 py-1 text-[11px] font-medium text-white transition-colors"
                      >
                        <Download className="h-3 w-3" />
                        <span>.tex (Restored)</span>
                      </button>
                    </div>
                  )}
                </div>

                {/* Output Tab Content */}
                {outputTab === "latex" && (
                  <pre className="max-h-72 overflow-y-auto rounded-xl border border-zinc-200 dark:border-zinc-800 bg-zinc-50 dark:bg-zinc-950 p-3 font-mono text-[11px] leading-relaxed text-zinc-800 dark:text-zinc-200 whitespace-pre-wrap">
                    {displayedLatex}
                  </pre>
                )}

                {outputTab === "cover" && (
                  <div className="rounded-xl border border-zinc-200 dark:border-zinc-800 bg-zinc-50 dark:bg-zinc-950 p-3.5 space-y-2.5">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold text-zinc-800 dark:text-zinc-200">
                        Tailored Recruiter / Application Note
                      </span>
                      <button
                        type="button"
                        onClick={() => handleCopy(refineResult.cover_note, "cover")}
                        className="inline-flex items-center gap-1 rounded-lg border border-zinc-200 dark:border-zinc-700 bg-white dark:bg-zinc-800 px-2.5 py-1 text-[11px] font-medium text-zinc-700 dark:text-zinc-200 hover:border-violet-500/50 transition-colors"
                      >
                        {copiedKey === "cover" ? (
                          <Check className="h-3 w-3 text-emerald-500" />
                        ) : (
                          <Copy className="h-3 w-3" />
                        )}
                        <span>Copy Note</span>
                      </button>
                    </div>
                    <p className="text-xs leading-relaxed text-zinc-700 dark:text-zinc-300 whitespace-pre-wrap">
                      {refineResult.cover_note || "No cover note generated."}
                    </p>
                  </div>
                )}

                {outputTab === "qa" && (
                  <div className="space-y-2">
                    {screeningItems.length === 0 ? (
                      <p className="text-xs text-zinc-500">
                        No screening questions generated for this role.
                      </p>
                    ) : (
                      screeningItems.map((qa, idx) => (
                        <div
                          key={idx}
                          className="rounded-xl border border-zinc-200 dark:border-zinc-800 bg-zinc-50 dark:bg-zinc-950 p-3 space-y-1"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <p className="text-xs font-semibold text-zinc-900 dark:text-zinc-100">
                              {qa.question || qa.q}
                            </p>
                            <button
                              type="button"
                              onClick={() => handleCopy(qa.answer || qa.a, `qa-${idx}`)}
                              className="shrink-0 rounded p-1 text-zinc-400 hover:text-violet-500"
                              title="Copy answer"
                            >
                              {copiedKey === `qa-${idx}` ? (
                                <Check className="h-3.5 w-3.5 text-emerald-500" />
                              ) : (
                                <Copy className="h-3.5 w-3.5" />
                              )}
                            </button>
                          </div>
                          <p className="text-xs text-zinc-600 dark:text-zinc-300 leading-relaxed">
                            {qa.answer || qa.a}
                          </p>
                        </div>
                      ))
                    )}
                  </div>
                )}
              </>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
