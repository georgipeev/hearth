/**
 * Relative-URL API helper for Hearth.
 * Uses relative paths ("api/...") so Hearth works identically standalone ("/")
 * and mounted under Stony Ln Labs Web Hub ("/hearth/").
 */

function getUrlProfileParam() {
  const params = new URLSearchParams(window.location.search);
  return params.get("profile");
}

function buildUrl(path) {
  const pinned = getUrlProfileParam();
  if (!pinned) return path;
  const sep = path.includes("?") ? "&" : "?";
  return `${path}${sep}profile=${encodeURIComponent(pinned)}`;
}

async function request(path, options = {}) {
  const url = buildUrl(path);
  const res = await fetch(url, {
    credentials: "same-origin",
    headers: {
      ...(options.body && !(options.body instanceof FormData)
        ? { "Content-Type": "application/json" }
        : {}),
      ...(options.headers || {}),
    },
    ...options,
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      if (err && err.detail) detail = err.detail;
    } catch (_) {
      // ignore
    }
    throw new Error(detail);
  }
  return res.json();
}

export const api = {
  getUrlProfileParam,

  bootstrap: () => request("api/bootstrap"),
  logout: () => request("api/auth/logout", { method: "POST" }),

  saveLayout: (layout) =>
    request("api/profile/layout", {
      method: "PUT",
      body: JSON.stringify({ layout }),
    }),

  resetLayout: () => request("api/profile/reset", { method: "POST" }),

  renameProfile: (name) =>
    request("api/profile", {
      method: "PATCH",
      body: JSON.stringify({ name }),
    }),

  switchProfile: (profileId) =>
    request("api/profiles/switch", {
      method: "POST",
      body: JSON.stringify({ profile_id: profileId }),
    }),

  cloneProfile: (name, profileId = null) =>
    request("api/profiles/clone", {
      method: "POST",
      body: JSON.stringify({ name, profile_id: profileId }),
    }),

  deleteProfile: (profileId) =>
    request(`api/profiles/${encodeURIComponent(profileId)}`, {
      method: "DELETE",
    }),

  updateSettings: (patch) =>
    request("api/settings", {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),

  uploadLogo: (file) => {
    const fd = new FormData();
    fd.append("file", file);
    return request("api/branding/logo", {
      method: "POST",
      body: fd,
    });
  },

  resetLogo: () => request("api/branding/logo", { method: "DELETE" }),

  getWeather: (force = false) =>
    request(`api/weather${force ? "?force=1" : ""}`),

  searchLocations: (q) =>
    request(`api/weather/search?q=${encodeURIComponent(q)}`),

  getNotes: () => request("api/notes"),
  addNote: (text, author, color) =>
    request("api/notes", {
      method: "POST",
      body: JSON.stringify({ text, author, color }),
    }),
  pinNote: (id) =>
    request(`api/notes/${encodeURIComponent(id)}/pin`, { method: "POST" }),
  deleteNote: (id) =>
    request(`api/notes/${encodeURIComponent(id)}`, { method: "DELETE" }),

  getTodos: () => request("api/todos"),
  addTodo: (text) =>
    request("api/todos", {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
  toggleTodo: (id) =>
    request(`api/todos/${encodeURIComponent(id)}/toggle`, { method: "POST" }),
  deleteTodo: (id) =>
    request(`api/todos/${encodeURIComponent(id)}`, { method: "DELETE" }),
  clearCompletedTodos: () =>
    request("api/todos/clear-completed", { method: "POST" }),

  getCalendar: (force = false) =>
    request(`api/calendar${force ? "?force=1" : ""}`),

  getPhotos: (force = false) =>
    request(`api/photos${force ? "?force=1" : ""}`),

  getSimpliSafe: (force = false) =>
    request(`api/simplisafe${force ? "?force=1" : ""}`),
  startSimpliSafeAuth: () =>
    request("api/simplisafe/auth/start", { method: "POST" }),
  completeSimpliSafeAuth: (code_or_url) =>
    request("api/simplisafe/auth/complete", {
      method: "POST",
      body: JSON.stringify({ code_or_url }),
    }),

  getNest: (force = false) =>
    request(`api/nest${force ? "?force=1" : ""}`),
  controlNest: (deviceId, payload) =>
    request(`api/nest/${encodeURIComponent(deviceId)}/control`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getSpeakers: (force = false) =>
    request(`api/speakers${force ? "?force=1" : ""}`),
  controlSpeaker: (speakerId, action, value = null) =>
    request(`api/speakers/${encodeURIComponent(speakerId)}/control`, {
      method: "POST",
      body: JSON.stringify({ action, value }),
    }),

  getCountdowns: (force = false) =>
    request(`api/countdowns${force ? "?force=1" : ""}`),
  addCountdown: (title, target_date, icon) =>
    request("api/countdowns", {
      method: "POST",
      body: JSON.stringify({ title, target_date, icon }),
    }),
  deleteCountdown: (id) =>
    request(`api/countdowns/${encodeURIComponent(id)}`, { method: "DELETE" }),
  restoreHiddenCountdowns: () =>
    request("api/countdowns/restore-hidden", { method: "POST" }),

  getDaily: (refresh = false) =>
    request(`api/daily${refresh ? "?refresh=1" : ""}`),

  getSystemStatus: () => request("api/system-status"),
};
