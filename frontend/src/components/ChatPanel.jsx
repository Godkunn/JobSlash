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
    <div className="mt-2.5">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="inline-flex items-center gap-2 rounded-full border border-slate-700/80 bg-slate-900/90 px-3 py-1 text-xs font-medium text-slate-300 hover:border-indigo-500/60 hover:text-indigo-300 transition-colors"
      >
        <Cpu className="h-3.5 w-3.5 text-indigo-400" />
        <span>Under the Hood</span>
        <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-400">
          {toolsCalled.length} tool{toolsCalled.length === 1 ? "" : "s"}
        </span>
        {memoryUpdated && (
          <span className="rounded bg-emerald-500/15 border border-emerald-500/30 px-1.5 py-0.5 text-[10px] text-emerald-300">
            Memory Synced
          </span>
        )}
        <span className="text-[10px] text-slate-400">{Math.round(latencyMs)} ms</span>
        {open ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
      </button>

      {open && (
        <div className="mt-2 rounded-xl border border-slate-800 bg-slate-950/90 p-3 text-xs text-slate-300 space-y-2.5 shadow-inner">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <div className="rounded-lg border border-slate-800/80 bg-slate-900/60 p-2">
              <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-slate-400">
                <Wrench className="h-3 w-3 text-indigo-400" />
                <span>tools_called</span>
              </div>
              <div className="mt-1 font-mono text-xs text-indigo-300 break-words">
                {toolsCalled.length > 0 ? toolsCalled.join(", ") : "none"}
              </div>
            </div>

            <div className="rounded-lg border border-slate-800/80 bg-slate-900/60 p-2">
              <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-slate-400">
                <Brain className="h-3 w-3 text-emerald-400" />
                <span>memory_updated</span>
              </div>
              <div className="mt-1 font-mono text-xs">
                <span
                  className={
                    memoryUpdated
                      ? "text-emerald-400 font-semibold"
                      : "text-slate-400"
                  }
                >
                  {String(memoryUpdated)}
                </span>
              </div>
            </div>

            <div className="rounded-lg border border-slate-800/80 bg-slate-900/60 p-2">
              <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-slate-400">
                <Clock className="h-3 w-3 text-amber-400" />
                <span>latency_ms</span>
              </div>
              <div className="mt-1 font-mono text-xs text-amber-300">
                {Number(latencyMs).toFixed(1)} ms
              </div>
            </div>

            <div className="rounded-lg border border-slate-800/80 bg-slate-900/60 p-2">
              <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-slate-400">
                <Clock className="h-3 w-3 text-cyan-400" />
                <span>retrieval_latency_ms</span>
              </div>
              <div className="mt-1 font-mono text-xs text-cyan-300">
                {Number(retrievalLatencyMs).toFixed(1)} ms
              </div>
            </div>
          </div>

          <div className="rounded-lg border border-slate-800/80 bg-slate-900/60 p-2">
            <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-slate-400 mb-1">
              <Filter className="h-3 w-3 text-indigo-400" />
              <span>extracted_filters</span>
            </div>
            <pre className="overflow-x-auto font-mono text-[11px] text-slate-300 whitespace-pre-wrap">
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
    <div className="flex flex-col h-full rounded-2xl border border-slate-800/90 bg-slate-900/60 backdrop-blur-sm overflow-hidden shadow-xl">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-slate-800/80 px-4 py-3 bg-slate-900/90">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-500/20 border border-indigo-500/30">
            <Sparkles className="h-4 w-4 text-indigo-400" />
          </div>
          <div>
            <h2 className="text-sm font-semibold text-slate-100">
              JobSlash Copilot
            </h2>
            <p className="text-[11px] text-slate-400">
              Hybrid pgvector + FTS RRF search with multi-turn memory
            </p>
          </div>
        </div>
        {messages.length > 0 && (
          <button
            type="button"
            onClick={onResetConversation}
            title="Start a fresh conversation"
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 bg-slate-800/70 px-2.5 py-1 text-xs text-slate-300 hover:bg-slate-800 hover:text-white transition-colors"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            <span>New Chat</span>
          </button>
        )}
      </div>

      {/* Messages list */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4">
        {messages.length === 0 ? (
          <div className="flex flex-col justify-center h-full max-w-md mx-auto text-center space-y-4 py-8">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-500/15 border border-indigo-500/30 text-indigo-400">
              <Sparkles className="h-6 w-6" />
            </div>
            <div className="space-y-1.5">
              <h3 className="text-base font-semibold text-slate-100">
                Ask JobSlash in natural language
              </h3>
              <p className="text-xs text-slate-400 leading-relaxed">
                Specify roles, tech stack, minimum salary in INR/LPA, remote or city preferences, and exclusions. Follow up across turns to refine or compare roles.
              </p>
            </div>
            <div className="flex flex-col gap-2 pt-2">
              <span className="text-[11px] uppercase tracking-wider text-slate-500 font-medium">
                Try a starter query
              </span>
              {STARTER_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => handleChipClick(prompt)}
                  className="text-left rounded-xl border border-slate-800 bg-slate-900/90 px-3.5 py-2.5 text-xs text-slate-200 hover:border-indigo-500/50 hover:bg-slate-800/80 transition-all"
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
                  className={`max-w-[90%] rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                    isUser
                      ? "bg-indigo-600 text-white rounded-br-sm shadow-md"
                      : "bg-slate-800/90 border border-slate-700/70 text-slate-100 rounded-bl-sm"
                  }`}
                >
                  {isUser ? (
                    <p className="whitespace-pre-wrap">{msg.content}</p>
                  ) : (
                    <div className="prose prose-invert prose-sm max-w-none prose-p:my-1.5 prose-ul:my-1.5 prose-li:my-0.5 prose-headings:text-slate-100 prose-a:text-indigo-400 hover:prose-a:text-indigo-300">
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
            <div className="rounded-2xl rounded-bl-sm border border-slate-700/70 bg-slate-800/80 px-4 py-3 text-xs text-slate-300 flex items-center gap-2.5">
              <div className="flex gap-1">
                <span className="h-2 w-2 rounded-full bg-indigo-400 animate-bounce" />
                <span className="h-2 w-2 rounded-full bg-indigo-400 animate-bounce [animation-delay:150ms]" />
                <span className="h-2 w-2 rounded-full bg-indigo-400 animate-bounce [animation-delay:300ms]" />
              </div>
              <span>Running hybrid RRF search &amp; evaluating tools...</span>
            </div>
          </div>
        )}
        <div ref={endRef} />
      </div>

      {/* Quick chips bar when conversation is active */}
      {messages.length > 0 && (
        <div className="px-4 py-2 border-t border-slate-800/60 bg-slate-950/40 flex items-center gap-2 overflow-x-auto">
          {STARTER_PROMPTS.map((prompt) => (
            <button
              key={prompt}
              type="button"
              disabled={isLoading}
              onClick={() => handleChipClick(prompt)}
              className="shrink-0 rounded-full border border-slate-800 bg-slate-900 px-3 py-1 text-[11px] text-slate-300 hover:border-indigo-500/50 hover:text-indigo-300 disabled:opacity-50 transition-colors"
            >
              {prompt}
            </button>
          ))}
        </div>
      )}

      {/* Input box */}
      <form
        onSubmit={handleSubmit}
        className="border-t border-slate-800/80 bg-slate-900/90 p-3 flex items-center gap-2"
      >
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={isLoading}
          placeholder="Ask for roles, refine location/salary, or compare top matches..."
          className="flex-1 rounded-xl border border-slate-700/80 bg-slate-950/90 px-3.5 py-2.5 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500 disabled:opacity-60"
        />
        <button
          type="submit"
          disabled={isLoading || !input.trim()}
          className="inline-flex items-center justify-center rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50 disabled:hover:bg-indigo-600 transition-colors shadow-sm"
        >
          <Send className="h-4 w-4" />
        </button>
      </form>
    </div>
  );
}
