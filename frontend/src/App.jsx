import React, { useState, useEffect, useCallback } from "react";
import {
  Zap,
  RefreshCw,
  Activity,
  Brain,
  Database,
  CheckCircle2,
  AlertTriangle,
  Sun,
  Moon,
  Search,
  Target,
  FileCode2,
  Sparkles,
  Menu,
  X,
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
  createTrackerItem,
} from "./lib/api.js";
import ChatPanel from "./components/ChatPanel.jsx";
import JobCardList from "./components/JobCardList.jsx";
import MemoryDrawer from "./components/MemoryDrawer.jsx";
import SystemStatsModal from "./components/SystemStatsModal.jsx";
import ResumeStudio from "./components/ResumeStudio.jsx";
import HuntTracker from "./components/HuntTracker.jsx";

const THEME_STORAGE_KEY = "jobslash_theme";

export default function App() {
  const [userId] = useState(() => getOrCreateUserId());
  const [theme, setTheme] = useState(() => {
    try {
      return window.localStorage.getItem(THEME_STORAGE_KEY) || "dark";
    } catch {
      return "dark";
    }
  });

  // Desktop workspace: "discover" | "hunt" | "resume"
  const [activeWorkspace, setActiveWorkspace] = useState("discover");
  // Mobile bottom dock: "discover" | "copilot" | "hunt" | "resume"
  const [mobileDockTab, setMobileDockTab] = useState("discover");
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);

  const [conversationId, setConversationId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [jobs, setJobs] = useState([]);
  const [searchLabel, setSearchLabel] = useState("Initial Active Tech Feed");
  const [preferences, setPreferences] = useState(null);
  const [stats, setStats] = useState(null);

  const [rawLatex, setRawLatex] = useState("");
  const [selectedResumeJob, setSelectedResumeJob] = useState(null);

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

  useEffect(() => {
    const isDark = theme === "dark";
    document.documentElement.classList.toggle("dark", isDark);
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // ignore storage failure
    }
  }, [theme]);

  const toggleTheme = () => {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  };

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
      // handled per settled promise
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
      // keep existing jobs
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
      showToast("Saved role — similar jobs receive a +0.10 affinity boost.", "success");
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

  const handleSyncSkillsFromResume = async ({
    skills = [],
    target_roles = [],
    experience_level = null,
  }) => {
    const existingSkills = Array.isArray(preferences?.skills) ? preferences.skills : [];
    const mergedSkills = Array.from(new Set([...existingSkills, ...skills]));
    const existingRoles = Array.isArray(preferences?.target_roles)
      ? preferences.target_roles
      : [];
    const mergedRoles = Array.from(new Set([...existingRoles, ...target_roles]));
    try {
      const updated = await updateUserPreferences(
        {
          skills: mergedSkills,
          target_roles: mergedRoles.length > 0 ? mergedRoles : undefined,
          experience_level: experience_level || preferences?.experience_level || undefined,
        },
        userId
      );
      setPreferences(updated);
      showToast(`Synced ${mergedSkills.length} resume skills to Memory Profile.`, "success");
    } catch (err) {
      showToast(`Skill sync failed: ${err.message}`, "error");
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

  const handleTailorJob = (job) => {
    setSelectedResumeJob(job);
    setActiveWorkspace("resume");
    setMobileDockTab("resume");
  };

  const handleSaveTailoredToTracker = async (payload) => {
    try {
      await createTrackerItem({
        user_id: userId,
        ...payload,
      });
      showToast("Saved tailored LaTeX & cover note to Application Tracker.", "success");
    } catch (err) {
      showToast(`Tracker save failed: ${err.message}`, "error");
    }
  };

  const switchDesktopTab = (tab) => {
    setActiveWorkspace(tab);
    setMobileDockTab(tab);
  };

  const switchMobileDock = (tab) => {
    setMobileDockTab(tab);
    if (tab === "copilot" || tab === "discover") {
      setActiveWorkspace("discover");
    } else {
      setActiveWorkspace(tab);
    }
  };

  const activeJobsCount = stats?.active_jobs_count ?? jobs.length ?? 0;
  const activeSkillsCount = Array.isArray(preferences?.skills)
    ? preferences.skills.length
    : 0;

  return (
    <div className="flex flex-col min-h-screen lg:h-screen lg:overflow-hidden bg-zinc-50 text-zinc-900 dark:bg-[#09090b] dark:text-zinc-100 pb-16 md:pb-0">
      {/* Top Minimalist Navbar */}
      <header className="sticky top-0 z-30 shrink-0 border-b border-zinc-200 dark:border-zinc-800/90 bg-white/90 dark:bg-zinc-950/90 backdrop-blur-md px-3 sm:px-4 lg:px-6 py-2.5">
        <div className="flex items-center justify-between gap-2">
          {/* Brand */}
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-violet-600 text-white shadow-sm">
              <Zap className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h1 className="text-sm sm:text-base font-bold tracking-tight text-zinc-900 dark:text-white">
                  JobSlash
                </h1>
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-medium text-emerald-700 dark:text-emerald-300 tabular-nums">
                  <Database className="h-2.5 w-2.5 text-emerald-500 dark:text-emerald-400" />
                  <span>{activeJobsCount} Jobs</span>
                </span>
              </div>
            </div>
          </div>

          {/* Desktop Workspace Tabs */}
          <nav
            aria-label="Workspace navigation"
            className="hidden md:flex items-center rounded-xl border border-zinc-200 dark:border-zinc-800 bg-zinc-100/80 dark:bg-zinc-900 p-0.5 text-xs"
          >
            <button
              type="button"
              onClick={() => switchDesktopTab("discover")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition-all ${
                activeWorkspace === "discover"
                  ? "bg-white dark:bg-zinc-800 text-zinc-900 dark:text-white shadow-sm"
                  : "text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200"
              }`}
            >
              <Search className="h-3.5 w-3.5 text-violet-500 dark:text-violet-400" />
              <span>Discover</span>
            </button>
            <button
              type="button"
              onClick={() => switchDesktopTab("hunt")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition-all ${
                activeWorkspace === "hunt"
                  ? "bg-white dark:bg-zinc-800 text-zinc-900 dark:text-white shadow-sm"
                  : "text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200"
              }`}
            >
              <Target className="h-3.5 w-3.5 text-emerald-500 dark:text-emerald-400" />
              <span>Hunt &amp; Tracker</span>
            </button>
            <button
              type="button"
              onClick={() => switchDesktopTab("resume")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition-all ${
                activeWorkspace === "resume"
                  ? "bg-white dark:bg-zinc-800 text-zinc-900 dark:text-white shadow-sm"
                  : "text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200"
              }`}
            >
              <FileCode2 className="h-3.5 w-3.5 text-violet-500 dark:text-violet-400" />
              <span>Resume Studio</span>
            </button>
          </nav>

          {/* Right Actions */}
          <div className="flex items-center gap-1.5 shrink-0">
            <div className="hidden md:flex items-center gap-1.5">
              <button
                type="button"
                onClick={handleSyncJobsNow}
                disabled={isSyncing}
                className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900 px-2.5 py-1.5 text-xs font-medium text-zinc-700 dark:text-zinc-200 hover:border-violet-500/50 disabled:opacity-50 transition-colors"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 text-cyan-500 dark:text-cyan-400 ${
                    isSyncing ? "animate-spin" : ""
                  }`}
                />
                <span className="hidden xl:inline">Sync Jobs Now</span>
                <span className="xl:hidden">Sync</span>
              </button>

              <button
                type="button"
                onClick={() => {
                  setIsStatsOpen(true);
                  handleRefreshStats();
                }}
                className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900 px-2.5 py-1.5 text-xs font-medium text-zinc-700 dark:text-zinc-200 hover:border-violet-500/50 transition-colors"
              >
                <Activity className="h-3.5 w-3.5 text-violet-500 dark:text-violet-400" />
                <span className="hidden xl:inline">{"System & Evals"}</span>
                <span className="xl:hidden">Evals</span>
              </button>

              <button
                type="button"
                onClick={() => setIsMemoryOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-1.5 text-xs font-medium text-emerald-700 dark:text-emerald-300 hover:bg-emerald-500/20 transition-colors"
              >
                <Brain className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
                <span className="hidden xl:inline">Memory Profile</span>
                <span className="xl:hidden">Memory</span>
                {activeSkillsCount > 0 && (
                  <span className="rounded-full bg-emerald-500/25 px-1.5 py-0.2 text-[10px] font-mono tabular-nums">
                    {activeSkillsCount}
                  </span>
                )}
              </button>
            </div>

            {/* Theme Toggle */}
            <button
              type="button"
              onClick={toggleTheme}
              aria-label="Toggle dark or light theme"
              title={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
              className="inline-flex items-center justify-center rounded-lg border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900 p-1.5 text-zinc-600 dark:text-zinc-300 hover:border-violet-500/50 transition-colors"
            >
              {theme === "dark" ? (
                <Sun className="h-4 w-4 text-amber-400" />
              ) : (
                <Moon className="h-4 w-4 text-violet-600" />
              )}
            </button>

            {/* Mobile Action Menu Trigger */}
            <button
              type="button"
              onClick={() => setIsMobileMenuOpen((prev) => !prev)}
              aria-label="Toggle mobile actions menu"
              className="md:hidden inline-flex items-center justify-center rounded-lg border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900 p-1.5 text-zinc-700 dark:text-zinc-200"
            >
              {isMobileMenuOpen ? (
                <X className="h-4 w-4" />
              ) : (
                <Menu className="h-4 w-4" />
              )}
            </button>
          </div>
        </div>

        {/* Mobile Dropdown Utility Actions */}
        {isMobileMenuOpen && (
          <div className="md:hidden mt-2.5 pt-2.5 border-t border-zinc-200 dark:border-zinc-800 grid grid-cols-3 gap-1.5">
            <button
              type="button"
              onClick={() => {
                setIsMobileMenuOpen(false);
                handleSyncJobsNow();
              }}
              disabled={isSyncing}
              className="flex flex-col items-center gap-1 rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-50 dark:bg-zinc-900 py-2 px-1 text-[11px] font-medium text-zinc-700 dark:text-zinc-200"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 text-cyan-500 ${isSyncing ? "animate-spin" : ""}`}
              />
              <span>Sync Jobs Now</span>
            </button>

            <button
              type="button"
              onClick={() => {
                setIsMobileMenuOpen(false);
                setIsStatsOpen(true);
                handleRefreshStats();
              }}
              className="flex flex-col items-center gap-1 rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-50 dark:bg-zinc-900 py-2 px-1 text-[11px] font-medium text-zinc-700 dark:text-zinc-200"
            >
              <Activity className="h-3.5 w-3.5 text-violet-500" />
              <span>{"System & Evals"}</span>
            </button>

            <button
              type="button"
              onClick={() => {
                setIsMobileMenuOpen(false);
                setIsMemoryOpen(true);
              }}
              className="flex flex-col items-center gap-1 rounded-lg border border-emerald-500/35 bg-emerald-500/10 py-2 px-1 text-[11px] font-medium text-emerald-700 dark:text-emerald-300"
            >
              <Brain className="h-3.5 w-3.5 text-emerald-500" />
              <span>Memory Profile</span>
            </button>
          </div>
        )}
      </header>

      {/* Toast alert */}
      {toast && (
        <div className="fixed bottom-20 md:bottom-4 right-3 sm:right-4 z-50 flex items-center gap-2 rounded-xl border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900 px-3.5 py-2.5 text-xs text-zinc-800 dark:text-zinc-200 shadow-xl max-w-[92vw] sm:max-w-md">
          {toast.type === "error" ? (
            <AlertTriangle className="h-4 w-4 text-rose-500 shrink-0" />
          ) : (
            <CheckCircle2 className="h-4 w-4 text-emerald-500 shrink-0" />
          )}
          <span>{toast.text}</span>
        </div>
      )}

      {/* Main Content */}
      <main className="flex-1 p-3 sm:p-4 lg:px-6 lg:overflow-hidden flex flex-col">
        {activeWorkspace === "discover" && (
          <div className="flex-1 grid grid-cols-1 lg:grid-cols-12 gap-3.5 lg:overflow-hidden">
            {/* Copilot Chat: hidden on mobile unless mobileDockTab === 'copilot' */}
            <section
              className={`lg:col-span-5 h-[75vh] md:h-[480px] lg:h-full lg:overflow-hidden ${
                mobileDockTab === "copilot" ? "block" : "hidden md:block"
              }`}
            >
              <ChatPanel
                messages={messages}
                onSendMessage={handleSendMessage}
                onResetConversation={handleResetConversation}
                isLoading={isChatLoading}
              />
            </section>

            {/* Job Feed: hidden on mobile when mobileDockTab === 'copilot' */}
            <section
              className={`lg:col-span-7 lg:h-full lg:overflow-hidden ${
                mobileDockTab === "copilot" ? "hidden md:block" : "block"
              }`}
            >
              <JobCardList
                jobs={jobs}
                savedJobIds={savedJobIds}
                dismissedJobIds={dismissedJobIds}
                onFeedback={handleJobFeedback}
                onTailorJob={handleTailorJob}
                isFeedLoading={isFeedLoading}
                searchLabel={searchLabel}
              />
            </section>
          </div>
        )}

        {activeWorkspace === "hunt" && (
          <div className="flex-1 lg:h-full lg:overflow-hidden">
            <HuntTracker
              userId={userId}
              rawLatex={rawLatex}
              onChangeRawLatex={setRawLatex}
              preferences={preferences}
              onTailorJob={handleTailorJob}
              showToast={showToast}
            />
          </div>
        )}

        {activeWorkspace === "resume" && (
          <div className="flex-1 lg:h-full lg:overflow-hidden">
            <ResumeStudio
              userId={userId}
              jobs={jobs}
              selectedJob={selectedResumeJob}
              onSelectJob={setSelectedResumeJob}
              rawLatex={rawLatex}
              onChangeRawLatex={setRawLatex}
              onSyncSkillsToMemory={handleSyncSkillsFromResume}
              onSaveToTracker={handleSaveTailoredToTracker}
              showToast={showToast}
            />
          </div>
        )}
      </main>

      {/* Mobile Bottom Navigation Dock (< md) */}
      <nav
        aria-label="Mobile bottom navigation"
        className="md:hidden fixed bottom-0 inset-x-0 z-40 border-t border-zinc-200 dark:border-zinc-800 bg-white/95 dark:bg-zinc-950/95 backdrop-blur-md grid grid-cols-4 px-1 py-1.5"
      >
        {[
          { id: "discover", label: "Discover", icon: Search },
          { id: "copilot", label: "Copilot", icon: Sparkles },
          { id: "hunt", label: "Hunt", icon: Target },
          { id: "resume", label: "Resume", icon: FileCode2 },
        ].map((tab) => {
          const Icon = tab.icon;
          const active = mobileDockTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => switchMobileDock(tab.id)}
              className={`flex flex-col items-center justify-center gap-0.5 rounded-lg py-1 text-[11px] font-medium transition-colors ${
                active
                  ? "text-violet-600 dark:text-violet-400 bg-violet-500/10"
                  : "text-zinc-500 dark:text-zinc-400"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </nav>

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
