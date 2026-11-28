const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
const USER_ID_STORAGE_KEY = "jobslash_user_id";

function generateUuidV4() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

export function getOrCreateUserId() {
  try {
    const existing = window.localStorage.getItem(USER_ID_STORAGE_KEY);
    if (
      existing &&
      /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(existing)
    ) {
      return existing;
    }
    const created = generateUuidV4();
    window.localStorage.setItem(USER_ID_STORAGE_KEY, created);
    return created;
  } catch {
    return generateUuidV4();
  }
}

async function requestJson(path, options = {}) {
  const url = `${API_BASE}${path}`;
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {}),
  };
  const response = await fetch(url, {
    ...options,
    headers,
  });
  if (!response.ok) {
    let errorDetail = `HTTP ${response.status}`;
    try {
      const errJson = await response.json();
      errorDetail = errJson.detail || errJson.error || errorDetail;
    } catch {
      // keep default status text
    }
    throw new Error(typeof errorDetail === "string" ? errorDetail : JSON.stringify(errorDetail));
  }
  return response.json();
}

export async function sendChatMessage({ userId, conversationId = null, message }) {
  const payload = {
    user_id: userId || getOrCreateUserId(),
    message,
  };
  if (conversationId) {
    payload.conversation_id = conversationId;
  }
  return requestJson("/api/chat", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function fetchJobs(params = {}) {
  const searchParams = new URLSearchParams();
  Object.entries(params).forEach(([key, val]) => {
    if (val !== undefined && val !== null && val !== "") {
      searchParams.set(key, String(val));
    }
  });
  const qs = searchParams.toString();
  const endpoint = "/api/jobs";
  return requestJson(qs ? `${endpoint}?${qs}` : endpoint, {
    method: "GET",
  });
}

export async function triggerJobSync(limit = 40) {
  const endpoint = "/api/jobs/sync";
  return requestJson(`${endpoint}?limit=${encodeURIComponent(limit)}`, {
    method: "POST",
  });
}

export async function recordJobFeedback(jobId, action, userId = null) {
  return requestJson(`/api/jobs/${jobId}/feedback`, {
    method: "POST",
    body: JSON.stringify({
      user_id: userId || getOrCreateUserId(),
      action,
    }),
  });
}

export async function fetchConversation(conversationId) {
  return requestJson(`/api/conversations/${conversationId}`, {
    method: "GET",
  });
}

export async function fetchUserPreferences(userId = null) {
  const uid = userId || getOrCreateUserId();
  return requestJson(`/api/users/${uid}/preferences`, {
    method: "GET",
  });
}

export async function updateUserPreferences(preferencesPayload, userId = null) {
  const uid = userId || getOrCreateUserId();
  return requestJson(`/api/users/${uid}/preferences`, {
    method: "PUT",
    body: JSON.stringify(preferencesPayload),
  });
}

export async function resetUserPreferences(userId = null) {
  const uid = userId || getOrCreateUserId();
  return requestJson(`/api/users/${uid}/preferences`, {
    method: "DELETE",
  });
}

export async function fetchSystemStats() {
  return requestJson("/api/system/stats", {
    method: "GET",
  });
}

export async function fetchSampleResume() {
  return requestJson("/api/resume/sample", {
    method: "GET",
  });
}

export async function stripResumePii(rawLatex) {
  return requestJson("/api/resume/strip-pii", {
    method: "POST",
    body: JSON.stringify({ raw_latex: rawLatex }),
  });
}

export async function refineResumeForJob(payload) {
  return requestJson("/api/resume/refine", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function scanHunterJobs(payload) {
  return requestJson("/api/hunter/scan", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function autoPrepareTopJobs(payload) {
  return requestJson("/api/hunter/auto-prepare", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function fetchTrackerItems(userId = null) {
  const uid = userId || getOrCreateUserId();
  return requestJson(`/api/hunter/tracker?user_id=${encodeURIComponent(uid)}`, {
    method: "GET",
  });
}

export async function createTrackerItem(payload) {
  return requestJson("/api/hunter/tracker", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateTrackerItem(itemId, payload, userId = null) {
  const uid = userId || getOrCreateUserId();
  return requestJson(`/api/hunter/tracker/${itemId}`, {
    method: "PATCH",
    body: JSON.stringify({
      user_id: uid,
      ...payload,
    }),
  });
}

export async function deleteTrackerItem(itemId, userId = null) {
  const uid = userId || getOrCreateUserId();
  return requestJson(
    `/api/hunter/tracker/${itemId}?user_id=${encodeURIComponent(uid)}`,
    {
      method: "DELETE",
    }
  );
}
