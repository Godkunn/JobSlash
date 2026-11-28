import React, { useState, useEffect } from "react";
import {
  Brain,
  X,
  Save,
  Trash2,
  Check,
  Code2,
  MapPin,
  IndianRupee,
  Ban,
  Building,
  FileText,
  Briefcase,
} from "lucide-react";

function listToCsv(arr) {
  if (!Array.isArray(arr)) return "";
  return arr.join(", ");
}

function csvToList(str) {
  if (!str) return [];
  return str
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

export default function MemoryDrawer({
  isOpen,
  onClose,
  preferences,
  onSavePreferences,
  onResetPreferences,
  isSaving,
}) {
  const [formState, setFormState] = useState({
    target_roles: "",
    skills: "",
    preferred_locations: "",
    prefer_remote: null,
    min_salary_inr: "",
    experience_level: "",
    excluded_keywords: "",
    excluded_companies: "",
    notes: "",
  });

  useEffect(() => {
    if (preferences) {
      setFormState({
        target_roles: listToCsv(preferences.target_roles),
        skills: listToCsv(preferences.skills),
        preferred_locations: listToCsv(preferences.preferred_locations),
        prefer_remote:
          preferences.prefer_remote === true
            ? true
            : preferences.prefer_remote === false
            ? false
            : null,
        min_salary_inr:
          preferences.min_salary_inr !== null &&
          preferences.min_salary_inr !== undefined
            ? String(preferences.min_salary_inr)
            : "",
        experience_level: preferences.experience_level || "",
        excluded_keywords: listToCsv(preferences.excluded_keywords),
        excluded_companies: listToCsv(preferences.excluded_companies),
        notes: preferences.notes || "",
      });
    }
  }, [preferences, isOpen]);

  if (!isOpen) return null;

  const handleSubmit = (e) => {
    e.preventDefault();
    const minSalNum =
      formState.min_salary_inr !== "" &&
      !Number.isNaN(Number(formState.min_salary_inr))
        ? Math.max(0, parseInt(formState.min_salary_inr, 10))
        : null;

    const payload = {
      target_roles: csvToList(formState.target_roles),
      skills: csvToList(formState.skills),
      preferred_locations: csvToList(formState.preferred_locations),
      prefer_remote: formState.prefer_remote,
      min_salary_inr: minSalNum,
      experience_level: formState.experience_level || null,
      excluded_keywords: csvToList(formState.excluded_keywords),
      excluded_companies: csvToList(formState.excluded_companies),
      notes: formState.notes ? formState.notes.trim() : null,
    };
    onSavePreferences(payload);
  };

  const inputCls =
    "w-full rounded-lg border border-zinc-300 dark:border-zinc-700/80 bg-zinc-50 dark:bg-zinc-950 px-3 py-2 text-xs text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 dark:placeholder-zinc-500 focus:border-violet-500 focus:outline-none focus:ring-1 focus:ring-violet-500";

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-zinc-950/60 backdrop-blur-sm">
      <div className="relative flex h-full w-full max-w-md flex-col border-l border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-zinc-200 dark:border-zinc-800 px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-500/15 border border-emerald-500/30">
              <Brain className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                User Memory Profile
              </h2>
              <p className="text-[11px] text-zinc-500 dark:text-zinc-400">
                Synced across turns, Resume Studio &amp; Auto-Hunter
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close memory drawer"
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-100 dark:hover:bg-zinc-800 hover:text-zinc-700 dark:hover:text-zinc-200 transition-colors"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Form Body */}
        <form
          onSubmit={handleSubmit}
          className="flex-1 overflow-y-auto p-5 space-y-3.5 text-xs"
        >
          <div>
            <label className="flex items-center gap-1.5 font-medium text-zinc-700 dark:text-zinc-300 mb-1">
              <Briefcase className="h-3.5 w-3.5 text-violet-500 dark:text-violet-400" />
              <span>Target Roles (comma-separated)</span>
            </label>
            <input
              type="text"
              value={formState.target_roles}
              onChange={(e) =>
                setFormState({ ...formState, target_roles: e.target.value })
              }
              placeholder="Backend Intern, Python Developer"
              className={inputCls}
            />
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-medium text-zinc-700 dark:text-zinc-300 mb-1">
              <Code2 className="h-3.5 w-3.5 text-emerald-500 dark:text-emerald-400" />
              <span>Skills (skills)</span>
            </label>
            <input
              type="text"
              value={formState.skills}
              onChange={(e) =>
                setFormState({ ...formState, skills: e.target.value })
              }
              placeholder="Python, FastAPI, PostgreSQL, Docker"
              className={inputCls}
            />
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-medium text-zinc-700 dark:text-zinc-300 mb-1">
              <MapPin className="h-3.5 w-3.5 text-cyan-500 dark:text-cyan-400" />
              <span>Preferred Locations (preferred_locations)</span>
            </label>
            <input
              type="text"
              value={formState.preferred_locations}
              onChange={(e) =>
                setFormState({
                  ...formState,
                  preferred_locations: e.target.value,
                })
              }
              placeholder="Bengaluru, Hyderabad, Remote"
              className={inputCls}
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block font-medium text-zinc-700 dark:text-zinc-300 mb-1">
                Remote Mode (prefer_remote)
              </label>
              <select
                value={
                  formState.prefer_remote === true
                    ? "true"
                    : formState.prefer_remote === false
                    ? "false"
                    : "any"
                }
                onChange={(e) => {
                  const val = e.target.value;
                  setFormState({
                    ...formState,
                    prefer_remote:
                      val === "true" ? true : val === "false" ? false : null,
                  });
                }}
                className={inputCls}
              >
                <option value="any">Any (Flexible)</option>
                <option value="true">Remote Only</option>
                <option value="false">Onsite / Hybrid</option>
              </select>
            </div>

            <div>
              <label className="block font-medium text-zinc-700 dark:text-zinc-300 mb-1">
                Experience Level
              </label>
              <select
                value={formState.experience_level}
                onChange={(e) =>
                  setFormState({
                    ...formState,
                    experience_level: e.target.value,
                  })
                }
                className={inputCls}
              >
                <option value="">Any Level</option>
                <option value="intern">Intern</option>
                <option value="junior">Junior</option>
                <option value="mid">Mid-Level</option>
                <option value="senior">Senior</option>
              </select>
            </div>
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-medium text-zinc-700 dark:text-zinc-300 mb-1">
              <IndianRupee className="h-3.5 w-3.5 text-amber-500 dark:text-amber-400" />
              <span>Minimum Salary INR (min_salary_inr)</span>
            </label>
            <input
              type="number"
              min="0"
              step="1000"
              value={formState.min_salary_inr}
              onChange={(e) =>
                setFormState({ ...formState, min_salary_inr: e.target.value })
              }
              placeholder="e.g. 40000 or 1800000"
              className={inputCls}
            />
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-medium text-zinc-700 dark:text-zinc-300 mb-1">
              <Ban className="h-3.5 w-3.5 text-rose-500 dark:text-rose-400" />
              <span>Excluded Keywords (excluded_keywords)</span>
            </label>
            <input
              type="text"
              value={formState.excluded_keywords}
              onChange={(e) =>
                setFormState({
                  ...formState,
                  excluded_keywords: e.target.value,
                })
              }
              placeholder="Web3, Crypto, PHP"
              className={inputCls}
            />
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-medium text-zinc-700 dark:text-zinc-300 mb-1">
              <Building className="h-3.5 w-3.5 text-rose-500 dark:text-rose-400" />
              <span>Excluded Companies (excluded_companies)</span>
            </label>
            <input
              type="text"
              value={formState.excluded_companies}
              onChange={(e) =>
                setFormState({
                  ...formState,
                  excluded_companies: e.target.value,
                })
              }
              placeholder="Comma-separated companies to hide"
              className={inputCls}
            />
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-medium text-zinc-700 dark:text-zinc-300 mb-1">
              <FileText className="h-3.5 w-3.5 text-zinc-400" />
              <span>Additional Notes (notes)</span>
            </label>
            <textarea
              rows={2}
              value={formState.notes}
              onChange={(e) =>
                setFormState({ ...formState, notes: e.target.value })
              }
              placeholder="Custom preferences or notes..."
              className={inputCls}
            />
          </div>

          {/* Actions footer */}
          <div className="pt-4 border-t border-zinc-200 dark:border-zinc-800 flex items-center justify-between gap-2">
            <button
              type="button"
              disabled={isSaving}
              onClick={onResetPreferences}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/35 bg-rose-500/10 px-3 py-2 text-xs font-medium text-rose-600 dark:text-rose-300 hover:bg-rose-500/20 disabled:opacity-50 transition-colors"
            >
              <Trash2 className="h-3.5 w-3.5" />
              <span>Clear Memory</span>
            </button>

            <button
              type="submit"
              disabled={isSaving}
              className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-4 py-2 text-xs font-medium text-white hover:bg-violet-500 disabled:opacity-50 transition-colors shadow-sm"
            >
              {isSaving ? (
                <Check className="h-3.5 w-3.5 animate-pulse" />
              ) : (
                <Save className="h-3.5 w-3.5" />
              )}
              <span>Save Profile</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
