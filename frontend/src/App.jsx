import React, { useState, useEffect, useCallback } from "react";
import {
  Zap,
  RefreshCw,
  Activity,
  Brain,
  Database,
  CheckCircle2,
  AlertTriangle,
} from "lucide-react";
import {
  getOrCreateUserId,
  sendChatMessage,
  fetchJobs,
  triggerJobSync,
  recordJobFeedback,
  fetchUserPreferences,
  updateUserPreferences,
  resetUserPreferences,
  fetchSystemStats,
} from "./lib/api.js";
import ChatPanel from "./components/ChatPanel.jsx";
import JobCardList from "./components/JobCardList.jsx";
import MemoryDrawer from "./components/MemoryDrawer.jsx";
import SystemStatsModal from "./components/SystemStatsModal.jsx";

export default function App() {
  const [userId] = useState(() => getOrCreateUserId());
  const [conversationId, setConversationId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [jobs, setJobs] = useState([]);
  const [searchLabel, setSearchLabel] = useState("Initial Active Tech Feed");
  const [preferences, setPreferences] = useState(null);
  const [stats, setStats] = useState(null);

  const [savedJobIds, setSavedJobIds] = useState(() => new Set());
  const [dismissedJobIds, setDismissedJobIds] = useState(() => new Set());

  const [isChatLoading, setIsChatLoading] = useState(false);
  const [isFeedLoading, setIsFeedLoading] = useState(true);
  const [isSyncing, setIsSyncing] = useState(false);
  const [isSavingMemory, setIsSavingMemory] = useState(false);
  const [isRefreshingStats, setIsRefreshingStats] = useState(false);

  const [isMemoryOpen, setIsMemoryOpen] = useState(false);
  const [isStatsOpen, setIsStatsOpen] = useState(false);
  const [toast, setToast] = useState(null);

  const showToast = useCallback((text, type = "info") => {
    setToast({ text, type });
    setTimeout(() => {
      setToast((prev) => (prev?.text === text ? null : prev));
    }, 3500);
  }, []);

  const loadInitialData = useCallback(async () => {
    setIsFeedLoading(true);
    try {
      const [jobsData, prefsData, statsData] = await Promise.allSettled([
        fetchJobs({ limit: 30 }),
        fetchUserPreferences(userId),
        fetchSystemStats(),
      ]);

      if (jobsData.status === "fulfilled" && jobsData.value?.jobs) {
        setJobs(jobsData.value.jobs);
      }
      if (prefsData.status === "fulfilled" && prefsData.value) {
        setPreferences(prefsData.value);
      }
      if (statsData.status === "fulfilled" && statsData.value) {
        setStats(statsData.value);
      }
    } catch {
      // handled gracefully per settled promise
    } finally {
      setIsFeedLoading(false);
    }
  }, [userId]);

  useEffect(() => {
    loadInitialData();
  }, [loadInitialData]);

  const handleSendMessage = async (text) => {
    const userMsg = {
      id: `user-${Date.now()}`,
      role: "user",
      content: text,
    };
    setMessages((prev) => [...prev, userMsg]);
    setIsChatLoading(true);

    try {
      const resp = await sendChatMessage({
        userId,
        conversationId,
        message: text,
      });

      if (resp.conversation_id) {
        setConversationId(resp.conversation_id);
      }

      const assistantMsg = {
        id: `assistant-${Date.now()}`,
        role: "assistant",
        content: resp.reply || "Done.",
        trace: resp.trace || null,
      };
      setMessages((prev) => [...prev, assistantMsg]);

      if (Array.isArray(resp.jobs_returned)) {
        setJobs(resp.jobs_returned);
        setSearchLabel(
          resp.jobs_returned.length > 0
            ? "Hybrid RRF Search Matches"
            : "0 Matching Roles Found"
        );
      }

      if (resp.memory_snapshot) {
        setPreferences(resp.memory_snapshot);
      }
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: `err-${Date.now()}`,
          role: "assistant",
          content: `**Request Error:** ${err.message || "Unable to reach backend API."}`,
        },
      ]);
    } finally {
      setIsChatLoading(false);
    }
  };

  const handleResetConversation = async () => {
    setConversationId(null);
    setMessages([]);
    setSearchLabel("Initial Active Tech Feed");
    try {
      const data = await fetchJobs({ limit: 30 });
      if (data?.jobs) setJobs(data.jobs);
    } catch {
      // keep existing jobs on offline fallback
    }
  };

  const handleSyncJobsNow = async () => {
    if (isSyncing) return;
    setIsSyncing(true);
    try {
      const summary = await triggerJobSync(25);
      showToast(
        `Sync complete: ${summary.jobs_fetched ?? 0} fetched, ${
          summary.embedding_calls_saved ?? 0
        } embeddings skipped via SHA-256 dedup.`,
        "success"
      );
      const [jobsData, statsData] = await Promise.allSettled([
        fetchJobs({ limit: 30 }),
        fetchSystemStats(),
      ]);
      if (jobsData.status === "fulfilled" && jobsData.value?.jobs && !conversationId) {
        setJobs(jobsData.value.jobs);
      }
      if (statsData.status === "fulfilled" && statsData.value) {
        setStats(statsData.value);
      }
    } catch (err) {
      showToast(`Sync failed: ${err.message}`, "error");
    } finally {
      setIsSyncing(false);
    }
  };

  const handleJobFeedback = async (jobId, action) => {
    if (action === "save") {
      setSavedJobIds((prev) => {
        const next = new Set(prev);
        next.add(jobId);
        return next;
      });
      showToast("Saved role — similar jobs will receive a +0.10 affinity boost.", "success");
    } else if (action === "dismiss") {
      setDismissedJobIds((prev) => {
        const next = new Set(prev);
        next.add(jobId);
        return next;
      });
      showToast("Dismissed role — excluded from future recommendations.", "info");
    }

    try {
      await recordJobFeedback(jobId, action, userId);
    } catch {
      // non-blocking telemetry
    }
  };

  const handleSavePreferences = async (payload) => {
    setIsSavingMemory(true);
    try {
      const updated = await updateUserPreferences(payload, userId);
      setPreferences(updated);
      showToast("User memory profile updated.", "success");
      setIsMemoryOpen(false);
    } catch (err) {
      showToast(`Failed to update preferences: ${err.message}`, "error");
    } finally {
      setIsSavingMemory(false);
    }
  };

  const handleResetPreferences = async () => {
    setIsSavingMemory(true);
    try {
      const cleared = await resetUserPreferences(userId);
      setPreferences(cleared);
      setSavedJobIds(new Set());
      setDismissedJobIds(new Set());
      showToast("User memory profile reset.", "info");
    } catch (err) {
      showToast(`Failed to reset preferences: ${err.message}`, "error");
    } finally {
      setIsSavingMemory(false);
    }
  };

  const handleRefreshStats = async () => {
    setIsRefreshingStats(true);
    try {
      const freshStats = await fetchSystemStats();
      setStats(freshStats);
    } catch (err) {
      showToast(`Could not load stats: ${err.message}`, "error");
    } finally {
      setIsRefreshingStats(false);
    }
  };

  const activeJobsCount = stats?.active_jobs_count ?? jobs.length ?? 0;
  const activeSkillsCount = Array.isArray(preferences?.skills)
    ? preferences.skills.length
    : 0;

  return (
    <div className="flex flex-col h-screen bg-slate-950 text-slate-100 overflow-hidden">
      {/* Top Header Bar */}
      <header className="shrink-0 border-b border-slate-800/90 bg-slate-900/80 backdrop-blur-md px-4 lg:px-6 py-3 flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-cyan-500 text-white shadow-md shadow-indigo-500/20">
            <Zap className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2.5">
              <h1 className="text-base font-bold tracking-tight text-white">
                JobSlash
              </h1>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                <Database className="h-3 w-3 text-emerald-400" />
                <span>{activeJobsCount} Active Indexed Jobs</span>
              </span>
            </div>
            <p className="text-[11px] text-slate-400 hidden sm:block">
              Conversational Hybrid RRF Job Discovery &amp; Multi-Turn Memory Engine
            </p>
          </div>
        </div>

        {/* Action buttons */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleSyncJobsNow}
            disabled={isSyncing}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/80 bg-slate-800/80 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-indigo-500/50 hover:bg-slate-800 hover:text-white disabled:opacity-50 transition-all"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-cyan-400 ${
                isSyncing ? "animate-spin" : ""
              }`}
            />
            <span>Sync Jobs Now</span>
          </button>

          <button
            type="button"
            onClick={() => {
              setIsStatsOpen(true);
              handleRefreshStats();
            }}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/80 bg-slate-800/80 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-indigo-500/50 hover:bg-slate-800 hover:text-white transition-all"
          >
            <Activity className="h-3.5 w-3.5 text-indigo-400" />
            <span>{"System & Evals"}</span>
          </button>

          <button
            type="button"
            onClick={() => setIsMemoryOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-500/25 transition-all"
          >
            <Brain className="h-3.5 w-3.5 text-emerald-400" />
            <span>Memory Profile</span>
            {activeSkillsCount > 0 && (
              <span className="rounded-full bg-emerald-500/30 px-1.5 py-0.2 text-[10px] font-mono text-emerald-200">
                {activeSkillsCount}
              </span>
            )}
          </button>
        </div>
      </header>

      {/* Toast alert */}
      {toast && (
        <div className="fixed bottom-4 right-4 z-50 flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-900/95 px-4 py-2.5 text-xs text-slate-200 shadow-2xl">
          {toast.type === "error" ? (
            <AlertTriangle className="h-4 w-4 text-rose-400 shrink-0" />
          ) : (
            <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" />
          )}
          <span>{toast.text}</span>
        </div>
      )}

      {/* Main Two-Column Workspace */}
      <main className="flex-1 grid grid-cols-1 lg:grid-cols-12 gap-4 p-4 lg:px-6 overflow-hidden">
        <section className="lg:col-span-5 xl:col-span-5 h-full overflow-hidden">
          <ChatPanel
            messages={messages}
            onSendMessage={handleSendMessage}
            onResetConversation={handleResetConversation}
            isLoading={isChatLoading}
          />
        </section>

        <section className="lg:col-span-7 xl:col-span-7 h-full overflow-hidden">
          <JobCardList
            jobs={jobs}
            savedJobIds={savedJobIds}
            dismissedJobIds={dismissedJobIds}
            onFeedback={handleJobFeedback}
            isFeedLoading={isFeedLoading}
            searchLabel={searchLabel}
          />
        </section>
      </main>

      {/* Drawers & Modals */}
      <MemoryDrawer
        isOpen={isMemoryOpen}
        onClose={() => setIsMemoryOpen(false)}
        preferences={preferences}
        onSavePreferences={handleSavePreferences}
        onResetPreferences={handleResetPreferences}
        isSaving={isSavingMemory}
      />

      <SystemStatsModal
        isOpen={isStatsOpen}
        onClose={() => setIsStatsOpen(false)}
        stats={stats}
        onRefreshStats={handleRefreshStats}
        isRefreshing={isRefreshingStats}
      />
    </div>
  );
}
