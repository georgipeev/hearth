/**
 * Main Hearth dashboard application controller.
 */

import { api } from "./api.js";
import { HearthGrid } from "./grid.js";
import { initTouchKeyboard, isOskEnabled, setOskPreference } from "./keyboard.js";
import {
  renderCalendar,
  renderClock,
  renderCountdowns,
  renderDaily,
  renderMusic,
  renderNotes,
  renderPhotos,
  renderPreviewWidget,
  renderSecurity,
  renderSystemStatus,
  renderThermostat,
  renderTodos,
  renderWeather,
} from "./widgets.js";

const state = {
  profile: null,
  profiles: [],
  settings: {},
  catalog: [],
  catalogMap: new Map(),
  notes: [],
  todos: [],
  countdowns: [],
  hiddenCountdownCount: 0,
  calendar: null,
  photos: null,
  speakers: null,
  nest: null,
  simplisafe: null,
  weather: null,
  daily: null,
  systemStatus: null,
  ui: {
    editMode: false,
    noteComposerOpen: false,
    noteColor: "amber",
    countdownFormOpen: false,
    dailyTab: "joke",
    jokeRevealed: false,
    triviaPicked: null,
    selectedStatusId: "host",
    calendarZoom: "week",
    calendarAnchor: null,
    calendarSelectedDay: null,
    calendarSelectedEventId: null,
    photoIndex: 0,
    photoPaused: false,
    photoFitMode: "contain",
    selectedSpeakerId: null,
    draggingVolume: false,
    selectedNestId: null,
    nestPendingTemp: {},
    ssFilter: "all",
    ssAuthUrl: "",
    pendingAccent: "#f59e0b",
    pendingWeatherSelection: null,
  },
};

let grid = null;
let saveTimer = null;
let toastTimer = null;
let photoSlideTimer = null;
const nestDebounceTimers = new Map();

function showToast(msg) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.hidden = true;
  }, 2600);
}

function applyBranding() {
  const s = state.settings;
  document.getElementById("brandTitle").textContent = s.brand_title || "Stony Ln";
  document.getElementById("brandSubtitle").textContent = s.brand_subtitle || "Hearth";
  document.title = `${s.brand_subtitle || "Hearth"} — ${s.brand_title || "Stony Ln"}`;
  if (s.accent_color) {
    document.documentElement.style.setProperty("--accent", s.accent_color);
  }
  const cacheBust = `?v=${Date.now()}`;
  document.getElementById("brandLogoImg").src = `api/branding/logo${cacheBust}`;
  document.getElementById("settingsLogoPreview").src = `api/branding/logo${cacheBust}`;
}

function updateProfileBadge() {
  if (!state.profile) return;
  document.getElementById("profileNameLabel").textContent = state.profile.name;
  document.getElementById("drawerProfileName").textContent = state.profile.name;

  const total = state.profiles.length;
  const multi = total > 1;
  const prevBtn = document.getElementById("prevProfileBtn");
  const nextBtn = document.getElementById("nextProfileBtn");
  const dotsEl = document.getElementById("profileDots");
  if (prevBtn) prevBtn.hidden = !multi;
  if (nextBtn) nextBtn.hidden = !multi;
  if (dotsEl) {
    if (!multi || total > 8) {
      dotsEl.hidden = true;
      dotsEl.innerHTML = "";
    } else {
      dotsEl.hidden = false;
      dotsEl.innerHTML = state.profiles
        .map((p) => `<span class="profile-pager-dot${p.id === state.profile.id ? " active" : ""}"></span>`)
        .join("");
    }
  }
}

function syncUrlProfileParam(profileId) {
  if (!api.getUrlProfileParam() || !profileId) return;
  const params = new URLSearchParams(window.location.search);
  params.set("profile", profileId);
  const qs = params.toString();
  window.history.replaceState({}, "", `${window.location.pathname}${qs ? `?${qs}` : ""}`);
}

let isProfileSwitching = false;

function resetCanvasTransform(canvas) {
  canvas.style.transition = "";
  canvas.style.transform = "";
  canvas.style.opacity = "";
}

function applySwitchedProfile(res) {
  state.profile = res.profile;
  state.profiles = res.profiles;
  syncUrlProfileParam(state.profile.id);
  grid.setLayout(state.profile.layout);
  updateProfileBadge();
  const profileModal = document.getElementById("profileModal");
  if (profileModal && !profileModal.hidden) {
    renderProfileList();
  }
  const renameInput = document.getElementById("renameProfileInput");
  if (renameInput) renameInput.value = state.profile.name;
  const hint = document.getElementById("kioskUrlHint");
  if (hint) hint.textContent = `?profile=${state.profile.id}`;
}

async function switchToProfile(profileId, { direction = 0, fromSwipe = false } = {}) {
  if (!profileId || isProfileSwitching) return;
  if (state.profile && profileId === state.profile.id) {
    if (fromSwipe) {
      const canvas = document.getElementById("gridCanvas");
      canvas.style.transition = "transform 0.2s ease, opacity 0.2s ease";
      canvas.style.transform = "translateX(0px)";
      canvas.style.opacity = "1";
      setTimeout(() => resetCanvasTransform(canvas), 210);
    }
    return;
  }

  isProfileSwitching = true;
  const canvas = document.getElementById("gridCanvas");
  const slideOutPx = direction === 0 ? 0 : -direction * 54;
  const slideInPx = direction === 0 ? 0 : direction * 54;

  try {
    if (direction !== 0 && canvas) {
      canvas.style.transition = fromSwipe
        ? "transform 0.14s ease-in, opacity 0.14s ease-in"
        : "transform 0.15s ease-in, opacity 0.15s ease-in";
      canvas.style.transform = `translateX(${slideOutPx}px)`;
      canvas.style.opacity = "0";
      await new Promise((r) => setTimeout(r, 140));
    }

    const res = await api.switchProfile(profileId);
    applySwitchedProfile(res);

    if (direction !== 0 && canvas) {
      canvas.style.transition = "none";
      canvas.style.transform = `translateX(${slideInPx}px)`;
      canvas.style.opacity = "0";
      void canvas.offsetWidth;
      canvas.style.transition = "transform 0.22s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.22s ease";
      canvas.style.transform = "translateX(0px)";
      canvas.style.opacity = "1";
      setTimeout(() => resetCanvasTransform(canvas), 230);
    }

    const idx = state.profiles.findIndex((p) => p.id === state.profile.id);
    const pos = idx >= 0 && state.profiles.length > 1 ? ` (${idx + 1}/${state.profiles.length})` : "";
    showToast(`${state.profile.name}${pos}`);
  } catch (err) {
    if (canvas) resetCanvasTransform(canvas);
    showToast(`Switch failed: ${err.message}`);
  } finally {
    isProfileSwitching = false;
  }
}

async function stepProfile(delta, opts = {}) {
  const list = state.profiles || [];
  if (list.length <= 1 || !state.profile) {
    if (opts.fromSwipe) {
      const canvas = document.getElementById("gridCanvas");
      if (canvas) {
        canvas.style.transition = "transform 0.2s ease, opacity 0.2s ease";
        canvas.style.transform = "translateX(0px)";
        canvas.style.opacity = "1";
        setTimeout(() => resetCanvasTransform(canvas), 210);
      }
    }
    return;
  }
  const curIdx = Math.max(0, list.findIndex((p) => p.id === state.profile.id));
  const nextIdx = (curIdx + delta + list.length) % list.length;
  const dir = delta >= 0 ? 1 : -1;
  await switchToProfile(list[nextIdx].id, { direction: dir, ...opts });
}

function renderWidgetsOfType(type) {
  if (!grid) return;
  for (const item of grid.getLayout()) {
    if (item.type !== type) continue;
    const body = grid.getBodyElement(item.id);
    const actions = grid.getActionsElement(item.id);
    if (body) renderWidgetContent(item, body, actions);
  }
}

const widgetHandlers = {
  openSettings: () => openSettingsModal(),

  refreshWeather: async (force = false) => {
    try {
      state.weather = await api.getWeather(force);
      renderWidgetsOfType("weather");
      await widgetHandlers.refreshSystemStatus();
    } catch (err) {
      console.error("Weather fetch failed:", err);
    }
  },

  refreshDaily: async (refresh = false) => {
    try {
      state.daily = await api.getDaily(refresh);
      state.ui.jokeRevealed = false;
      state.ui.triviaPicked = null;
      renderWidgetsOfType("daily");
    } catch (err) {
      console.error("Daily content fetch failed:", err);
    }
  },

  refreshSystemStatus: async () => {
    try {
      state.systemStatus = await api.getSystemStatus();
      renderWidgetsOfType("system");
    } catch (err) {
      console.error("System status failed:", err);
    }
  },

  addNote: async (text, author, color) => {
    const res = await api.addNote(text, author, color);
    state.notes = res.notes;
    state.ui.noteComposerOpen = false;
    renderWidgetsOfType("notes");
    showToast("Note posted");
  },

  pinNote: async (id) => {
    const res = await api.pinNote(id);
    state.notes = res.notes;
    renderWidgetsOfType("notes");
  },

  deleteNote: async (id) => {
    const res = await api.deleteNote(id);
    state.notes = res.notes;
    renderWidgetsOfType("notes");
  },

  addTodo: async (text) => {
    const res = await api.addTodo(text);
    state.todos = res.todos;
    renderWidgetsOfType("todos");
  },

  toggleTodo: async (id) => {
    const res = await api.toggleTodo(id);
    state.todos = res.todos;
    renderWidgetsOfType("todos");
  },

  deleteTodo: async (id) => {
    const res = await api.deleteTodo(id);
    state.todos = res.todos;
    renderWidgetsOfType("todos");
  },

  clearCompletedTodos: async () => {
    const res = await api.clearCompletedTodos();
    state.todos = res.todos;
    renderWidgetsOfType("todos");
    showToast("Cleared completed to-dos");
  },

  refreshSimpliSafe: async (force = false) => {
    try {
      state.simplisafe = await api.getSimpliSafe(force);
      renderWidgetsOfType("security");
      if (force) await widgetHandlers.refreshSystemStatus();
    } catch (err) {
      console.error("SimpliSafe fetch failed:", err);
    }
  },

  startSimpliSafeAuth: async () => {
    try {
      const res = await api.startSimpliSafeAuth();
      state.ui.ssAuthUrl = res.auth_url;
      window.open(res.auth_url, "_blank", "noopener");
      renderWidgetsOfType("security");
      showToast("SimpliSafe login opened in a new tab");
    } catch (err) {
      showToast(`SimpliSafe error: ${err.message}`);
    }
  },

  completeSimpliSafeAuth: async (codeOrUrl) => {
    try {
      state.simplisafe = await api.completeSimpliSafeAuth(codeOrUrl);
      state.ui.ssAuthUrl = "";
      renderWidgetsOfType("security");
      await widgetHandlers.refreshSystemStatus();
      showToast("SimpliSafe connected!");
    } catch (err) {
      showToast(`SimpliSafe error: ${err.message}`);
    }
  },

  refreshNest: async (force = false) => {
    try {
      state.nest = await api.getNest(force);
      renderWidgetsOfType("thermostat");
      if (force) await widgetHandlers.refreshSystemStatus();
    } catch (err) {
      console.error("Nest fetch failed:", err);
    }
  },

  setNestMode: async (deviceId, mode) => {
    try {
      state.nest = await api.controlNest(deviceId, { action: "set_mode", mode });
      delete state.ui.nestPendingTemp[deviceId];
      renderWidgetsOfType("thermostat");
      showToast(`Thermostat mode: ${mode}`);
    } catch (err) {
      showToast(`Nest error: ${err.message}`);
    }
  },

  nudgeNestTemp: (thermostat, delta, rangeSide, unit) => {
    const id = thermostat.id;
    const isC = unit === "C";
    const mode = thermostat.mode || "HEAT";
    const prev = state.ui.nestPendingTemp[id] || {
      mode,
      heat: isC ? thermostat.heat_c : thermostat.heat_f,
      cool: isC ? thermostat.cool_c : thermostat.cool_f,
    };
    const next = { ...prev, mode };
    if (mode === "HEAT" || rangeSide === "heat") {
      next.heat = Number(((next.heat ?? (isC ? 20 : 68)) + delta).toFixed(1));
    } else if (mode === "COOL" || rangeSide === "cool") {
      next.cool = Number(((next.cool ?? (isC ? 23 : 73)) + delta).toFixed(1));
    }
    state.ui.nestPendingTemp[id] = next;
    renderWidgetsOfType("thermostat");

    clearTimeout(nestDebounceTimers.get(id));
    nestDebounceTimers.set(
      id,
      setTimeout(async () => {
        try {
          const payload =
            mode === "HEATCOOL"
              ? { action: "set_temp", heat_temp: next.heat, cool_temp: next.cool, unit }
              : { action: "set_temp", temp: mode === "HEAT" ? next.heat : next.cool, unit };
          state.nest = await api.controlNest(id, payload);
          delete state.ui.nestPendingTemp[id];
          renderWidgetsOfType("thermostat");
          showToast("Nest target updated");
        } catch (err) {
          delete state.ui.nestPendingTemp[id];
          renderWidgetsOfType("thermostat");
          showToast(`Nest error: ${err.message}`);
        }
      }, 650)
    );
  },

  refreshSpeakers: async (force = false) => {
    if (state.ui.draggingVolume && !force) return;
    try {
      state.speakers = await api.getSpeakers(force);
      if (!state.ui.draggingVolume) renderWidgetsOfType("music");
      if (force) await widgetHandlers.refreshSystemStatus();
    } catch (err) {
      console.error("Speakers fetch failed:", err);
    }
  },

  controlSpeaker: async (speakerId, action, value = null) => {
    try {
      state.speakers = await api.controlSpeaker(speakerId, action, value);
      renderWidgetsOfType("music");
    } catch (err) {
      showToast(`Speaker control: ${err.message}`);
    }
  },

  refreshPhotos: async (force = false) => {
    try {
      state.photos = await api.getPhotos(force);
      const list = state.photos?.photos || [];
      if (list.length > 0 && state.ui.photoIndex >= list.length) {
        state.ui.photoIndex = 0;
      }
      renderWidgetsOfType("photos");
      resetPhotoSlideshowTimer();
      await widgetHandlers.refreshSystemStatus();
    } catch (err) {
      console.error("Photos fetch failed:", err);
    }
  },

  stepPhoto: (delta) => {
    const list = state.photos?.photos || [];
    if (list.length <= 1) return;
    if (state.photos?.shuffle && delta > 0 && list.length > 2) {
      let next = state.ui.photoIndex;
      while (next === state.ui.photoIndex) {
        next = Math.floor(Math.random() * list.length);
      }
      state.ui.photoIndex = next;
    } else {
      state.ui.photoIndex = ((state.ui.photoIndex + delta) % list.length + list.length) % list.length;
    }
    renderWidgetsOfType("photos");
    resetPhotoSlideshowTimer();
  },

  refreshCalendar: async (force = false) => {
    try {
      state.calendar = await api.getCalendar(force);
      const cdRes = await api.getCountdowns(false);
      state.countdowns = cdRes.countdowns || [];
      state.hiddenCountdownCount = cdRes.hidden_count || 0;
      renderWidgetsOfType("calendar");
      renderWidgetsOfType("countdown");
      await widgetHandlers.refreshSystemStatus();
    } catch (err) {
      console.error("Calendar fetch failed:", err);
    }
  },

  addCountdown: async (title, targetDate, icon) => {
    const res = await api.addCountdown(title, targetDate, icon);
    state.countdowns = res.countdowns || [];
    state.hiddenCountdownCount = res.hidden_count || 0;
    state.ui.countdownFormOpen = false;
    renderWidgetsOfType("countdown");
    showToast("Countdown added");
  },

  deleteCountdown: async (id) => {
    const res = await api.deleteCountdown(id);
    state.countdowns = res.countdowns || [];
    state.hiddenCountdownCount = res.hidden_count || 0;
    renderWidgetsOfType("countdown");
    showToast(id.startsWith("cal-") ? "Hidden from countdowns" : "Countdown removed");
  },

  restoreHiddenCountdowns: async () => {
    const res = await api.restoreHiddenCountdowns();
    state.countdowns = res.countdowns || [];
    state.hiddenCountdownCount = res.hidden_count || 0;
    renderWidgetsOfType("countdown");
    showToast("Restored hidden calendar trips");
  },
};

function renderWidgetContent(item, bodyEl, actionsEl) {
  switch (item.type) {
    case "clock":
      renderClock(bodyEl, state);
      break;
    case "weather":
      renderWeather(bodyEl, actionsEl, state, widgetHandlers);
      break;
    case "notes":
      renderNotes(bodyEl, actionsEl, state, widgetHandlers);
      break;
    case "countdown":
      renderCountdowns(bodyEl, actionsEl, state, widgetHandlers);
      break;
    case "calendar":
      renderCalendar(bodyEl, actionsEl, state, widgetHandlers);
      break;
    case "photos":
      renderPhotos(bodyEl, actionsEl, state, widgetHandlers);
      break;
    case "music":
      renderMusic(bodyEl, actionsEl, state, widgetHandlers);
      break;
    case "thermostat":
      renderThermostat(bodyEl, actionsEl, state, widgetHandlers);
      break;
    case "security":
      renderSecurity(bodyEl, actionsEl, state, widgetHandlers);
      break;
    case "daily":
      renderDaily(bodyEl, actionsEl, state, widgetHandlers);
      break;
    case "system":
      renderSystemStatus(bodyEl, actionsEl, state, widgetHandlers);
      break;
    case "todos":
      renderTodos(bodyEl, actionsEl, state, widgetHandlers);
      break;
    default:
      renderPreviewWidget(item.type, bodyEl);
      break;
  }
}

function resetPhotoSlideshowTimer() {
  clearInterval(photoSlideTimer);
  const secs = Math.max(4, Number(state.photos?.slide_seconds || 15));
  photoSlideTimer = setInterval(() => {
    const list = state.photos?.photos || [];
    if (state.ui.photoPaused || state.ui.editMode || list.length <= 1) return;
    widgetHandlers.stepPhoto(1);
  }, secs * 1000);
}

function scheduleLayoutSave(layout) {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(async () => {
    try {
      const res = await api.saveLayout(layout);
      state.profile = res.profile;
      state.profiles = res.profiles;
      showToast(`Layout saved for ${state.profile.name}`);
    } catch (err) {
      showToast(`Save error: ${err.message}`);
    }
  }, 280);
}

// --- Edit Mode & Add App Drawer ---

function setEditMode(enabled) {
  state.ui.editMode = enabled;
  grid.setEditMode(enabled);
  const toggleBtn = document.getElementById("editToggleBtn");
  const toggleText = document.getElementById("editToggleText");
  const editBanner = document.getElementById("editBanner");
  toggleBtn.setAttribute("aria-pressed", String(enabled));
  toggleText.textContent = enabled ? "Done" : "Edit Layout";
  editBanner.hidden = !enabled;
  if (!enabled) {
    document.getElementById("drawerBackdrop").hidden = true;
  }
}

function renderCatalogDrawer() {
  const container = document.getElementById("widgetCatalogList");
  const activeTypes = new Set(grid.getLayout().map((w) => w.type));

  container.innerHTML = "";
  for (const item of state.catalog) {
    const isOnScreen = activeTypes.has(item.type);
    const card = document.createElement("div");
    card.className = "catalog-card";
    card.innerHTML = `
      <div class="catalog-info">
        <span class="catalog-icon">${item.icon}</span>
        <div>
          <div class="catalog-title-row">
            <span>${item.title}</span>
            ${item.phase === 2 ? '<span class="phase-badge">Phase 2 Preview</span>' : ""}
          </div>
          <div class="catalog-desc">${item.description}</div>
        </div>
      </div>
      <button type="button" class="btn ${isOnScreen ? "btn-ghost" : "btn-accent"} btn-sm">
        ${isOnScreen ? "Add Another" : "Add"}
      </button>
    `;
    card.querySelector("button").addEventListener("click", () => {
      grid.addWidget(item.type);
      renderCatalogDrawer();
      showToast(`Added ${item.title}`);
    });
    container.appendChild(card);
  }
}

// --- Profile Modal ---

function openProfileModal() {
  document.getElementById("renameProfileInput").value = state.profile?.name || "";
  document.getElementById("cloneProfileInput").value = "";
  document.getElementById("kioskUrlHint").textContent = `?profile=${state.profile?.id || "kitchen-kiosk"}`;
  renderProfileList();
  document.getElementById("profileModal").hidden = false;
}

function renderProfileList() {
  const list = document.getElementById("profileList");
  list.innerHTML = "";
  for (const p of state.profiles) {
    const isActive = state.profile && p.id === state.profile.id;
    const row = document.createElement("div");
    row.className = `profile-row ${isActive ? "active" : ""}`;
    row.innerHTML = `
      <div>
        <strong>${p.name}</strong>
        <div class="profile-row-id">${p.id}</div>
      </div>
      <div class="inline-row">
        ${
          isActive
            ? '<span class="phase-badge">Active</span>'
            : '<button type="button" class="btn btn-surface btn-sm" data-switch>Use</button>'
        }
        ${
          state.profiles.length > 1
            ? '<button type="button" class="btn btn-danger btn-sm" data-del>Delete</button>'
            : ""
        }
      </div>
    `;
    row.querySelector("[data-switch]")?.addEventListener("click", async () => {
      await switchToProfile(p.id);
    });

    row.querySelector("[data-del]")?.addEventListener("click", async () => {
      const res = await api.deleteProfile(p.id);
      applySwitchedProfile(res);
      showToast("Profile deleted");
    });

    list.appendChild(row);
  }
}

// --- Settings & Branding Modal ---

function openSettingsModal() {
  const s = state.settings;
  document.getElementById("settingBrandTitle").value = s.brand_title || "";
  document.getElementById("settingBrandSubtitle").value = s.brand_subtitle || "";
  document.getElementById("settingTempUnit").value = s.temp_unit || "F";
  document.getElementById("settingTimeFormat").value = s.time_format || "12h";
  document.getElementById("settingShowSeconds").value = String(Boolean(s.show_seconds));
  document.getElementById("weatherCitySearch").value = "";
  document.getElementById("weatherSearchResults").innerHTML = "";
  document.getElementById("currentWeatherLocationLabel").textContent = `Current: ${s.weather_city} (${s.weather_lat}, ${s.weather_lon})`;
  document.getElementById("logoUploadMsg").textContent = s.config_logo_active
    ? `Active from config.yaml: ${s.config_logo_path}`
    : "";
  document.getElementById("settingsSavedHint").textContent = "";

  state.ui.pendingAccent = s.accent_color || "#f59e0b";
  state.ui.pendingWeatherSelection = null;

  document.querySelectorAll("#accentSwatches .swatch").forEach((sw) => {
    sw.classList.toggle("active", sw.dataset.color.toLowerCase() === state.ui.pendingAccent.toLowerCase());
  });

  const oskSelect = document.getElementById("settingOskToggle");
  if (oskSelect) {
    oskSelect.value = isOskEnabled() ? "on" : "off";
  }

  const logoutBtn = document.getElementById("logoutBtn");
  if (logoutBtn) logoutBtn.hidden = !state.authEnabled;
  document.getElementById("settingsModal").hidden = false;
}

function wireUI() {
  // Edit Layout toggle
  document.getElementById("editToggleBtn").addEventListener("click", () => {
    setEditMode(!state.ui.editMode);
  });

  document.getElementById("addWidgetBtn").addEventListener("click", () => {
    renderCatalogDrawer();
    document.getElementById("drawerBackdrop").hidden = false;
  });

  document.getElementById("closeDrawerBtn").addEventListener("click", () => {
    document.getElementById("drawerBackdrop").hidden = true;
  });

  document.getElementById("drawerBackdrop").addEventListener("click", (e) => {
    if (e.target.id === "drawerBackdrop") e.target.hidden = true;
  });

  document.getElementById("resetLayoutBtn").addEventListener("click", async () => {
    const res = await api.resetLayout();
    state.profile = res.profile;
    state.profiles = res.profiles;
    grid.setLayout(state.profile.layout);
    showToast("Reset to default layout");
  });

  // Topbar actions
  document.getElementById("profileBtn").addEventListener("click", openProfileModal);
  document.getElementById("prevProfileBtn")?.addEventListener("click", () => stepProfile(-1));
  document.getElementById("nextProfileBtn")?.addEventListener("click", () => stepProfile(1));
  document.getElementById("settingsBtn").addEventListener("click", openSettingsModal);
  document.getElementById("brandLogoWrap").addEventListener("click", openSettingsModal);

  document.getElementById("fullscreenBtn").addEventListener("click", () => {
    if (!document.fullscreenElement) {
      document.documentElement.requestFullscreen?.().catch(() => {});
    } else {
      document.exitFullscreen?.().catch(() => {});
    }
  });

  // Close modals
  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById(btn.dataset.closeModal).hidden = true;
    });
  });

  document.querySelectorAll(".modal-backdrop").forEach((bd) => {
    bd.addEventListener("click", (e) => {
      if (e.target === bd) bd.hidden = true;
    });
  });

  // Profile actions
  document.getElementById("saveProfileNameBtn").addEventListener("click", async () => {
    const name = document.getElementById("renameProfileInput").value.trim();
    if (!name) return;
    const res = await api.renameProfile(name);
    state.profile = res.profile;
    state.profiles = res.profiles;
    updateProfileBadge();
    renderProfileList();
    showToast(`Renamed to ${state.profile.name}`);
  });

  document.getElementById("cloneProfileBtn").addEventListener("click", async () => {
    const name = document.getElementById("cloneProfileInput").value.trim();
    if (!name) return;
    const slugHint = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    const res = await api.cloneProfile(name, slugHint || null);
    applySwitchedProfile(res);
    document.getElementById("cloneProfileInput").value = "";
    showToast(`Created profile "${state.profile.name}"`);
  });

  // Keyboard shortcuts: [ / ] or Shift+ArrowLeft / Shift+ArrowRight to flip layouts
  window.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    let delta = 0;
    if (!e.shiftKey && (e.key === "[" || e.key === "]")) {
      delta = e.key === "]" ? 1 : -1;
    } else if (e.shiftKey && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
      delta = e.key === "ArrowRight" ? 1 : -1;
    } else {
      return;
    }
    if (state.profiles.length <= 1 || state.ui.editMode) return;
    const modalOpen = Array.from(document.querySelectorAll(".modal-backdrop")).some((m) => !m.hidden);
    const drawerOpen = !document.getElementById("drawerBackdrop").hidden;
    if (modalOpen || drawerOpen) return;
    const tag = (document.activeElement?.tagName || "").toUpperCase();
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    e.preventDefault();
    stepProfile(delta);
  });

  attachTwoFingerLayoutSwipe();

  // Accent swatches
  document.querySelectorAll("#accentSwatches .swatch").forEach((sw) => {
    sw.addEventListener("click", () => {
      state.ui.pendingAccent = sw.dataset.color;
      document.querySelectorAll("#accentSwatches .swatch").forEach((s) => s.classList.toggle("active", s === sw));
      document.documentElement.style.setProperty("--accent", state.ui.pendingAccent);
    });
  });

  // Logo upload & reset
  document.getElementById("logoFileInput").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const msg = document.getElementById("logoUploadMsg");
    msg.textContent = "Uploading logo…";
    try {
      const res = await api.uploadLogo(file);
      state.settings = res.settings;
      applyBranding();
      msg.textContent = "Custom logo updated!";
      showToast("Custom logo updated");
    } catch (err) {
      msg.textContent = err.message;
    } finally {
      e.target.value = "";
    }
  });

  document.getElementById("resetLogoBtn").addEventListener("click", async () => {
    const res = await api.resetLogo();
    state.settings = res.settings;
    applyBranding();
    document.getElementById("logoUploadMsg").textContent = "Reverted to default Hearth logo.";
    showToast("Default logo restored");
  });

  // Weather city search
  const doWeatherSearch = async () => {
    const q = document.getElementById("weatherCitySearch").value.trim();
    const box = document.getElementById("weatherSearchResults");
    if (q.length < 2) {
      box.innerHTML = `<div class="muted-small">Enter at least 2 characters.</div>`;
      return;
    }
    box.innerHTML = `<div class="muted-small">Searching Open-Meteo…</div>`;
    try {
      const res = await api.searchLocations(q);
      if (!res.results.length) {
        box.innerHTML = `<div class="muted-small">No matching cities found.</div>`;
        return;
      }
      box.innerHTML = "";
      for (const loc of res.results) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "search-result-btn";
        btn.textContent = `${loc.label} (${loc.lat}, ${loc.lon})`;
        btn.addEventListener("click", () => {
          state.ui.pendingWeatherSelection = loc;
          document.getElementById("currentWeatherLocationLabel").textContent = `Selected: ${loc.label} (${loc.lat}, ${loc.lon})`;
          box.innerHTML = "";
        });
        box.appendChild(btn);
      }
    } catch (err) {
      box.innerHTML = `<div class="muted-small">Search error: ${err.message}</div>`;
    }
  };

  document.getElementById("weatherSearchBtn").addEventListener("click", doWeatherSearch);
  document.getElementById("weatherCitySearch").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      doWeatherSearch();
    }
  });

  document.getElementById("settingOskToggle")?.addEventListener("change", (e) => {
    const on = e.target.value === "on";
    setOskPreference(on);
    showToast(on ? "Popup keyboard enabled for this browser" : "Popup keyboard disabled for this browser");
  });

  document.getElementById("logoutBtn")?.addEventListener("click", async () => {
    await api.logout();
    window.location.reload();
  });

  // Save settings
  document.getElementById("saveSettingsBtn").addEventListener("click", async () => {
    const patch = {
      brand_title: document.getElementById("settingBrandTitle").value.trim() || "Stony Ln",
      brand_subtitle: document.getElementById("settingBrandSubtitle").value.trim() || "Hearth",
      accent_color: state.ui.pendingAccent,
      temp_unit: document.getElementById("settingTempUnit").value,
      time_format: document.getElementById("settingTimeFormat").value,
      show_seconds: document.getElementById("settingShowSeconds").value === "true",
    };

    const weatherChanged =
      patch.temp_unit !== state.settings.temp_unit || Boolean(state.ui.pendingWeatherSelection);

    if (state.ui.pendingWeatherSelection) {
      patch.weather_city = state.ui.pendingWeatherSelection.label;
      patch.weather_lat = state.ui.pendingWeatherSelection.lat;
      patch.weather_lon = state.ui.pendingWeatherSelection.lon;
      patch.weather_configured = true;
    }

    state.settings = await api.updateSettings(patch);
    applyBranding();
    renderWidgetsOfType("clock");
    renderWidgetsOfType("calendar");
    renderWidgetsOfType("thermostat");
    if (weatherChanged) {
      await widgetHandlers.refreshWeather(true);
    }
    document.getElementById("settingsModal").hidden = true;
    showToast("Settings saved");
  });
}

function attachTwoFingerLayoutSwipe() {
  const stage = document.querySelector(".dashboard-stage");
  const canvas = document.getElementById("gridCanvas");
  if (!stage || !canvas) return;

  let mode = "idle"; // "idle" | "pending" | "swiping"
  let startX = 0;
  let startY = 0;
  let lastDx = 0;
  let startTime = 0;

  function midPoint(touches) {
    return {
      x: (touches[0].clientX + touches[1].clientX) / 2,
      y: (touches[0].clientY + touches[1].clientY) / 2,
    };
  }

  function isGestureBlocked(target) {
    if (state.ui.editMode || state.profiles.length <= 1 || isProfileSwitching) return true;
    const modalOpen = Array.from(document.querySelectorAll(".modal-backdrop")).some((m) => !m.hidden);
    const drawerOpen = !document.getElementById("drawerBackdrop").hidden;
    if (modalOpen || drawerOpen) return true;
    const tag = (target?.tagName || "").toUpperCase();
    return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
  }

  function snapBack() {
    canvas.style.transition = "transform 0.2s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.2s ease";
    canvas.style.transform = "translateX(0px)";
    canvas.style.opacity = "1";
    setTimeout(() => {
      if (mode === "idle" && !isProfileSwitching) {
        resetCanvasTransform(canvas);
      }
    }, 210);
  }

  stage.addEventListener(
    "touchstart",
    (e) => {
      if (e.touches.length === 2) {
        if (isGestureBlocked(e.target)) {
          mode = "idle";
          return;
        }
        const mid = midPoint(e.touches);
        startX = mid.x;
        startY = mid.y;
        lastDx = 0;
        startTime = performance.now();
        mode = "pending";
      } else if (e.touches.length > 2) {
        if (mode === "swiping") snapBack();
        mode = "idle";
      }
    },
    { passive: true },
  );

  stage.addEventListener(
    "touchmove",
    (e) => {
      if (mode === "idle") return;
      if (e.touches.length !== 2) {
        if (mode === "swiping") e.preventDefault();
        return;
      }

      const mid = midPoint(e.touches);
      const dx = mid.x - startX;
      const dy = mid.y - startY;

      if (mode === "pending") {
        if (Math.hypot(dx, dy) < 16) return;
        if (Math.abs(dx) > Math.abs(dy) * 1.25) {
          mode = "swiping";
        } else {
          mode = "idle";
          return;
        }
      }

      if (mode === "swiping") {
        e.preventDefault();
        lastDx = dx;
        const damped = Math.max(-110, Math.min(110, dx * 0.45));
        const fade = Math.max(0.55, 1 - Math.abs(damped) / 260);
        canvas.style.transition = "none";
        canvas.style.transform = `translateX(${damped}px)`;
        canvas.style.opacity = String(fade);
      }
    },
    { passive: false },
  );

  function finishTouch(e) {
    if (mode === "idle") return;
    if (e.touches.length >= 2) return;

    const wasSwiping = mode === "swiping";
    const dx = lastDx;
    const elapsed = performance.now() - startTime;
    mode = "idle";
    lastDx = 0;

    if (!wasSwiping) return;

    const shouldSwitch = Math.abs(dx) >= 75 || (Math.abs(dx) >= 36 && elapsed < 360);
    if (shouldSwitch) {
      stepProfile(dx < 0 ? 1 : -1, { fromSwipe: true });
    } else {
      snapBack();
    }
  }

  stage.addEventListener("touchend", finishTouch, { passive: true });
  stage.addEventListener("touchcancel", finishTouch, { passive: true });
}

async function init() {
  initTouchKeyboard();
  wireUI();

  const data = await api.bootstrap();
  state.profile = data.profile;
  state.profiles = data.profiles;
  state.settings = data.settings;
  state.authEnabled = Boolean(data.auth_enabled);
  state.catalog = data.catalog;
  state.catalogMap = new Map(data.catalog.map((c) => [c.type, c]));
  state.notes = data.notes || [];
  state.todos = data.todos || [];
  state.countdowns = data.countdowns || [];

  applyBranding();
  updateProfileBadge();

  grid = new HearthGrid(document.getElementById("gridCanvas"), {
    getCatalogItem: (type) => state.catalogMap.get(type),
    renderWidgetContent,
    onLayoutChange: scheduleLayoutSave,
    onRemoveWidget: () => {
      if (!document.getElementById("drawerBackdrop").hidden) {
        renderCatalogDrawer();
      }
    },
  });

  grid.setLayout(state.profile.layout);

  // Kick off async live data fetches
  await Promise.all([
    widgetHandlers.refreshWeather(false),
    widgetHandlers.refreshCalendar(false),
    widgetHandlers.refreshPhotos(false),
    widgetHandlers.refreshSpeakers(false),
    widgetHandlers.refreshNest(false),
    widgetHandlers.refreshSimpliSafe(false),
    widgetHandlers.refreshDaily(false),
    widgetHandlers.refreshSystemStatus(),
  ]);

  // Live clock tick
  setInterval(() => renderWidgetsOfType("clock"), 1000);

  // Periodic sync for family board (notes/todos/countdowns) & system status
  setInterval(async () => {
    try {
      const [n, t, c] = await Promise.all([
        api.getNotes(),
        api.getTodos(),
        api.getCountdowns(false),
      ]);
      if (!state.ui.noteComposerOpen) {
        state.notes = n.notes;
        renderWidgetsOfType("notes");
      }
      state.todos = t.todos;
      renderWidgetsOfType("todos");
      if (!state.ui.countdownFormOpen) {
        state.countdowns = c.countdowns || [];
        state.hiddenCountdownCount = c.hidden_count || 0;
        renderWidgetsOfType("countdown");
      }
    } catch (_) {
      // ignore transient LAN hiccups
    }
  }, 30000);

  setInterval(() => widgetHandlers.refreshSystemStatus(), 30000);
  setInterval(() => widgetHandlers.refreshSpeakers(false), 4000);
  setInterval(() => widgetHandlers.refreshNest(false), 60000);
  setInterval(() => widgetHandlers.refreshSimpliSafe(false), 60000);
  setInterval(() => widgetHandlers.refreshCalendar(false), 5 * 60 * 1000);
  setInterval(() => widgetHandlers.refreshPhotos(false), 15 * 60 * 1000);
  setInterval(() => widgetHandlers.refreshWeather(false), 10 * 60 * 1000);
}

init().catch((err) => {
  console.error("Hearth failed to initialize:", err);
  showToast(`Failed to load Hearth: ${err.message}`);
});
