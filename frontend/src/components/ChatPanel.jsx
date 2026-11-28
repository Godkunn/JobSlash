import React, { useState, useRef, useEffect } from "react";
import ReactMarkdown from "react-markdown";
import {
  Send,
  Sparkles,
  ChevronDown,
  ChevronUp,
  Cpu,
  Wrench,
  Filter,
  Brain,
  Clock,
  RotateCcw,
} from "lucide-react";

const STARTER_PROMPTS = [
  "Remote Python backend internships > ₹40k, no Web3",
  "Compare the top 2 roles for FastAPI experience",
  "Actually Bengaluru onsite is fine too",
];

function TraceInspector({ trace }) {
  const [open, setOpen] = useState(false);
  if (!trace) return null;

  const toolsCalled = Array.isArray(trace.tools_called) ? trace.tools_called : [];
  const extractedFilters = trace.extracted_filters || {};
  const memoryUpdated = Boolean(trace.memory_updated);
  const latencyMs = trace.latency_ms ?? 0;
  const retrievalLatencyMs = trace.retrieval_latency_ms ?? 0;

  return (
    <div className="mt-2">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="inline-flex items-center gap-1.5 rounded-full border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900 px-2.5 py-1 text-[11px] font-medium text-zinc-600 dark:text-zinc-300 hover:border-violet-500/50 hover:text-violet-600 dark:hover:text-violet-300 transition-colors"
      >
        <Cpu className="h-3 w-3 text-violet-500 dark:text-violet-400" />
        <span>Under the Hood</span>
        <span className="rounded bg-zinc-100 dark:bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-500 dark:text-zinc-400 tabular-nums">
          {toolsCalled.length} tool{toolsCalled.length === 1 ? "" : "s"}
        </span>
        {memoryUpdated && (
          <span className="rounded bg-emerald-500/10 border border-emerald-500/30 px-1.5 py-0.5 text-[10px] text-emerald-600 dark:text-emerald-300">
            Memory Synced
          </span>
        )}
        <span className="text-[10px] text-zinc-400 tabular-nums">
          {Math.round(latencyMs)} ms
        </span>
        {open ? (
          <ChevronUp className="h-3 w-3 opacity-70" />
        ) : (
          <ChevronDown className="h-3 w-3 opacity-70" />
        )}
      </button>

      {open && (
        <div className="mt-2 rounded-xl border border-zinc-200 dark:border-zinc-800 bg-zinc-50 dark:bg-zinc-950/90 p-3 text-xs text-zinc-700 dark:text-zinc-300 space-y-2">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <div className="rounded-lg border border-zinc-200/80 dark:border-zinc-800/80 bg-white dark:bg-zinc-900/70 p-2">
              <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-zinc-400">
                <Wrench className="h-3 w-3 text-violet-500 dark:text-violet-400" />
                <span>tools_called</span>
              </div>
              <div className="mt-1 font-mono text-[11px] text-violet-600 dark:text-violet-300 break-words">
                {toolsCalled.length > 0 ? toolsCalled.join(", ") : "none"}
              </div>
            </div>

            <div className="rounded-lg border border-zinc-200/80 dark:border-zinc-800/80 bg-white dark:bg-zinc-900/70 p-2">
              <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-zinc-400">
                <Brain className="h-3 w-3 text-emerald-500 dark:text-emerald-400" />
                <span>memory_updated</span>
              </div>
              <div className="mt-1 font-mono text-[11px]">
                <span
                  className={
                    memoryUpdated
                      ? "text-emerald-600 dark:text-emerald-400 font-semibold"
                      : "text-zinc-500 dark:text-zinc-400"
                  }
                >
                  {String(memoryUpdated)}
                </span>
              </div>
            </div>

            <div className="rounded-lg border border-zinc-200/80 dark:border-zinc-800/80 bg-white dark:bg-zinc-900/70 p-2">
              <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-zinc-400">
                <Clock className="h-3 w-3 text-amber-500 dark:text-amber-400" />
                <span>latency_ms</span>
              </div>
              <div className="mt-1 font-mono text-[11px] text-amber-600 dark:text-amber-300 tabular-nums">
                {Number(latencyMs).toFixed(1)} ms
              </div>
            </div>

            <div className="rounded-lg border border-zinc-200/80 dark:border-zinc-800/80 bg-white dark:bg-zinc-900/70 p-2">
              <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-zinc-400">
                <Clock className="h-3 w-3 text-cyan-500 dark:text-cyan-400" />
                <span>retrieval_latency_ms</span>
              </div>
              <div className="mt-1 font-mono text-[11px] text-cyan-600 dark:text-cyan-300 tabular-nums">
                {Number(retrievalLatencyMs).toFixed(1)} ms
              </div>
            </div>
          </div>

          <div className="rounded-lg border border-zinc-200/80 dark:border-zinc-800/80 bg-white dark:bg-zinc-900/70 p-2">
            <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-zinc-400 mb-1">
              <Filter className="h-3 w-3 text-violet-500 dark:text-violet-400" />
              <span>extracted_filters</span>
            </div>
            <pre className="overflow-x-auto font-mono text-[11px] text-zinc-700 dark:text-zinc-300 whitespace-pre-wrap">
              {JSON.stringify(extractedFilters, null, 2)}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
}

export default function ChatPanel({
  messages,
  onSendMessage,
  onResetConversation,
  isLoading,
}) {
  const [input, setInput] = useState("");
  const endRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isLoading]);

  const handleSubmit = (e) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || isLoading) return;
    setInput("");
    onSendMessage(trimmed);
  };

  const handleChipClick = (promptText) => {
    if (isLoading) return;
    onSendMessage(promptText);
  };

  return (
    <div className="flex flex-col h-full rounded-xl border border-zinc-200 dark:border-zinc-800/90 bg-white dark:bg-zinc-900/70 overflow-hidden shadow-sm">
      {/* Compact Header */}
      <div className="flex items-center justify-between border-b border-zinc-200 dark:border-zinc-800/80 px-4 py-2.5 bg-zinc-50/70 dark:bg-zinc-900/90">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-violet-500/15 border border-violet-500/30">
            <Sparkles className="h-3.5 w-3.5 text-violet-600 dark:text-violet-400" />
          </div>
          <div className="min-w-0">
            <h2 className="text-xs font-semibold text-zinc-900 dark:text-zinc-100 truncate">
              JobSlash Copilot
            </h2>
            <p className="text-[11px] text-zinc-500 dark:text-zinc-400 truncate">
              Hybrid RRF search &amp; multi-turn memory
            </p>
          </div>
        </div>
        {messages.length > 0 && (
          <button
            type="button"
            onClick={onResetConversation}
            title="Start a fresh conversation"
            className="inline-flex items-center gap-1 rounded-lg border border-zinc-200 dark:border-zinc-700/80 bg-white dark:bg-zinc-800/80 px-2.5 py-1 text-[11px] font-medium text-zinc-600 dark:text-zinc-300 hover:bg-zinc-100 dark:hover:bg-zinc-800 hover:text-zinc-900 dark:hover:text-white transition-colors shrink-0"
          >
            <RotateCcw className="h-3 w-3" />
            <span>New Chat</span>
          </button>
        )}
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto p-3.5 space-y-3.5">
        {messages.length === 0 ? (
          <div className="flex flex-col justify-center h-full max-w-sm mx-auto text-center space-y-3.5 py-6">
            <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-xl bg-violet-500/10 border border-violet-500/25 text-violet-600 dark:text-violet-400">
              <Sparkles className="h-5 w-5" />
            </div>
            <div className="space-y-1">
              <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                Ask JobSlash in plain English
              </h3>
              <p className="text-xs text-zinc-500 dark:text-zinc-400 leading-relaxed">
                Filter by tech stack, INR salary, remote/city, or exclusions. Refine or compare roles across turns.
              </p>
            </div>
            <div className="flex flex-col gap-1.5 pt-1">
              <span className="text-[10px] uppercase tracking-wider text-zinc-400 dark:text-zinc-500 font-semibold">
                Starter queries
              </span>
              {STARTER_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => handleChipClick(prompt)}
                  className="text-left rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-50/70 dark:bg-zinc-950/60 px-3 py-2 text-xs text-zinc-700 dark:text-zinc-200 hover:border-violet-500/50 hover:bg-violet-50/50 dark:hover:bg-zinc-800/80 transition-all"
                >
                  “{prompt}”
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg, idx) => {
            const isUser = msg.role === "user";
            return (
              <div
                key={msg.id || idx}
                className={`flex flex-col ${isUser ? "items-end" : "items-start"}`}
              >
                <div
                  className={`max-w-[92%] rounded-2xl px-3.5 py-2.5 text-[13px] leading-relaxed ${
                    isUser
                      ? "bg-violet-600 text-white rounded-br-sm shadow-sm"
                      : "bg-zinc-100 dark:bg-zinc-800/80 border border-zinc-200/80 dark:border-zinc-700/60 text-zinc-800 dark:text-zinc-100 rounded-bl-sm"
                  }`}
                >
                  {isUser ? (
                    <p className="whitespace-pre-wrap">{msg.content}</p>
                  ) : (
                    <div className="prose prose-zinc dark:prose-invert prose-sm max-w-none prose-p:my-1 prose-ul:my-1 prose-li:my-0.5 prose-headings:text-zinc-900 dark:prose-headings:text-zinc-100 prose-a:text-violet-600 dark:prose-a:text-violet-400">
                      <ReactMarkdown>{msg.content || ""}</ReactMarkdown>
                    </div>
                  )}
                </div>

                {!isUser && msg.trace && <TraceInspector trace={msg.trace} />}
              </div>
            );
          })
        )}

        {isLoading && (
          <div className="flex items-start">
            <div className="rounded-2xl rounded-bl-sm border border-zinc-200 dark:border-zinc-700/70 bg-zinc-100 dark:bg-zinc-800/80 px-3.5 py-2.5 text-xs text-zinc-600 dark:text-zinc-300 flex items-center gap-2">
              <div className="flex gap-1">
                <span className="h-1.5 w-1.5 rounded-full bg-violet-500 animate-bounce" />
                <span className="h-1.5 w-1.5 rounded-full bg-violet-500 animate-bounce [animation-delay:150ms]" />
                <span className="h-1.5 w-1.5 rounded-full bg-violet-500 animate-bounce [animation-delay:300ms]" />
              </div>
              <span>Searching hybrid index &amp; evaluating tools...</span>
            </div>
          </div>
        )}
        <div ref={endRef} />
      </div>

      {/* Quick follow-up chips */}
      {messages.length > 0 && (
        <div className="px-3 py-1.5 border-t border-zinc-200/80 dark:border-zinc-800/70 bg-zinc-50/50 dark:bg-zinc-950/40 flex items-center gap-1.5 overflow-x-auto">
          {STARTER_PROMPTS.map((prompt) => (
            <button
              key={prompt}
              type="button"
              disabled={isLoading}
              onClick={() => handleChipClick(prompt)}
              className="shrink-0 rounded-full border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900 px-2.5 py-1 text-[11px] text-zinc-600 dark:text-zinc-300 hover:border-violet-500/50 hover:text-violet-600 dark:hover:text-violet-300 disabled:opacity-50 transition-colors"
            >
              {prompt}
            </button>
          ))}
        </div>
      )}

      {/* Input */}
      <form
        onSubmit={handleSubmit}
        className="border-t border-zinc-200 dark:border-zinc-800/80 bg-zinc-50/80 dark:bg-zinc-900/90 p-2.5 flex items-center gap-2"
      >
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={isLoading}
          placeholder="Ask for roles, salary, location, or compare matches..."
          className="flex-1 min-w-0 rounded-lg border border-zinc-300 dark:border-zinc-700/80 bg-white dark:bg-zinc-950 px-3 py-2 text-xs sm:text-sm text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 dark:placeholder-zinc-500 focus:border-violet-500 focus:outline-none focus:ring-1 focus:ring-violet-500 disabled:opacity-60"
        />
        <button
          type="submit"
          disabled={isLoading || !input.trim()}
          aria-label="Send message"
          className="inline-flex items-center justify-center rounded-lg bg-violet-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-violet-500 disabled:opacity-50 disabled:hover:bg-violet-600 transition-colors shadow-sm shrink-0"
        >
          <Send className="h-4 w-4" />
        </button>
      </form>
    </div>
  );
}
