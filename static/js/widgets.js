/**
 * Widget renderers for Hearth (Phase 1 live apps + Phase 2 integration previews).
 */

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function setHeaderTools(actionsEl, buttons) {
  if (!actionsEl) return;
  const removeBtn = actionsEl.querySelector(".widget-remove-btn");
  actionsEl.innerHTML = "";
  for (const btn of buttons) {
    const el = document.createElement("button");
    el.type = "button";
    el.className = "widget-mini-btn";
    el.title = btn.title;
    el.textContent = btn.label;
    el.addEventListener("click", (e) => {
      e.stopPropagation();
      btn.onClick();
    });
    actionsEl.appendChild(el);
  }
  if (removeBtn) actionsEl.appendChild(removeBtn);
}

// --- 1. Clock ---

export function renderClock(bodyEl, state) {
  const now = new Date();
  const h24 = now.getHours();
  const is24 = state.settings.time_format === "24h";
  const showSec = Boolean(state.settings.show_seconds);

  let greeting = "Good Evening";
  if (h24 < 12) greeting = "Good Morning";
  else if (h24 < 17) greeting = "Good Afternoon";

  let hours = is24 ? h24 : h24 % 12 || 12;
  const mins = String(now.getMinutes()).padStart(2, "0");
  const secs = String(now.getSeconds()).padStart(2, "0");
  const ampm = is24 ? "" : h24 >= 12 ? "PM" : "AM";
  const timeStr = `${is24 ? String(hours).padStart(2, "0") : hours}:${mins}${showSec ? `:${secs}` : ""}`;

  const dateStr = now.toLocaleDateString(undefined, {
    weekday: "long",
    month: "long",
    day: "numeric",
  });

  bodyEl.innerHTML = `
    <div class="clock-wrap">
      <div class="clock-greeting">${esc(greeting)}</div>
      <div class="clock-time">${esc(timeStr)}${ampm ? `<span class="clock-ampm">${ampm}</span>` : ""}</div>
      <div class="clock-date">${esc(dateStr)}</div>
    </div>
  `;
}

// --- 2. Weather & Air Quality (Open-Meteo) ---

export function renderWeather(bodyEl, actionsEl, state, handlers) {
  setHeaderTools(actionsEl, [
    { label: "↻", title: "Refresh weather", onClick: () => handlers.refreshWeather(true) },
    { label: "📍", title: "Change location", onClick: () => handlers.openSettings() },
  ]);

  const w = state.weather;
  if (!w) {
    bodyEl.innerHTML = `<div class="muted-small" style="padding-top:12px;">Loading Open-Meteo weather &amp; air quality…</div>`;
    return;
  }
  if (!w.ok) {
    bodyEl.innerHTML = `
      <div class="weather-wrap">
        <div class="muted-small">${esc(w.error || "Weather unavailable.")}</div>
        <button class="btn btn-surface btn-sm" id="retryWeatherBtn" type="button">Try Again</button>
      </div>
    `;
    bodyEl.querySelector("#retryWeatherBtn")?.addEventListener("click", () => handlers.refreshWeather(true));
    return;
  }

  const cur = w.current || {};
  const aq = w.air_quality || {};
  const aqiLevel = aq.level || { label: "N/A", color: "muted" };
  const aqiClass = ["green", "amber", "orange", "red"].includes(aqiLevel.color)
    ? `aqi-${aqiLevel.color}`
    : "";

  const forecastHtml = (w.forecast || [])
    .map(
      (d) => `
      <div class="forecast-day">
        <span class="forecast-day-name">${esc(d.day)}</span>
        <span class="forecast-day-icon" title="${esc(d.condition)}">${esc(d.icon)}</span>
        <span class="forecast-temps">${d.high ?? "--"}°<span class="forecast-low">${d.low ?? "--"}°</span></span>
        <span class="forecast-rain">${d.precip > 0 ? `💧${d.precip}%` : "&nbsp;"}</span>
      </div>`
    )
    .join("");

  bodyEl.innerHTML = `
    <div class="weather-wrap">
      <div class="weather-hero">
        <div class="weather-now">
          <div class="weather-icon-big">${esc(cur.icon || "🌤️")}</div>
          <div>
            <div class="weather-temp">${cur.temp ?? "--"}°${esc(w.unit || "F")}</div>
            <div class="weather-cond">${esc(cur.condition || "")}</div>
            <div class="weather-city-row">${esc(w.city || "")}${!state.settings.weather_configured ? " • Set city in ⚙" : ""}</div>
          </div>
        </div>
        <div class="weather-metrics">
          <span class="metric-pill">Feels ${cur.feels_like ?? "--"}°</span>
          <span class="metric-pill">Wind ${cur.wind ?? "--"} ${esc(w.wind_unit || "mph")}</span>
          <span class="metric-pill">Hum ${cur.humidity ?? "--"}%</span>
          <span class="metric-pill ${aqiClass}">AQI ${aq.us_aqi ?? "--"} ${esc(aqiLevel.label)}</span>
          <span class="metric-pill">UV ${aq.uv_index ?? "--"} (${esc(aq.uv_level || "N/A")})</span>
          ${aq.pm25 != null ? `<span class="metric-pill">PM2.5 ${aq.pm25}</span>` : ""}
        </div>
      </div>
      <div class="forecast-strip">${forecastHtml}</div>
    </div>
  `;
}

// --- 3. Sticky Notes ---

const NOTE_COLORS = [
  { id: "amber", hex: "#fbbf24" },
  { id: "sky", hex: "#38bdf8" },
  { id: "sage", hex: "#4ade80" },
  { id: "coral", hex: "#fb7185" },
  { id: "lavender", hex: "#a78bfa" },
];

export function renderNotes(bodyEl, actionsEl, state, handlers) {
  setHeaderTools(actionsEl, [
    {
      label: state.ui.noteComposerOpen ? "−" : "+",
      title: "New sticky note",
      onClick: () => {
        state.ui.noteComposerOpen = !state.ui.noteComposerOpen;
        renderNotes(bodyEl, actionsEl, state, handlers);
      },
    },
  ]);

  const composerHtml = state.ui.noteComposerOpen
    ? `
      <form class="notes-composer" id="noteComposerForm">
        <textarea id="noteTextInput" placeholder="Leave a note for the family…" maxlength="400" required></textarea>
        <div class="notes-composer-row">
          <input id="noteAuthorInput" type="text" placeholder="From (optional)" maxlength="32" />
          <div class="note-color-dots">
            ${NOTE_COLORS.map(
              (c) => `
              <button type="button" class="note-dot ${state.ui.noteColor === c.id ? "active" : ""}"
                data-color="${c.id}" style="background:${c.hex}" title="${c.id}"></button>`
            ).join("")}
          </div>
          <button type="submit" class="btn btn-accent btn-sm">Post</button>
        </div>
      </form>`
    : "";

  const notesHtml =
    state.notes.length === 0
      ? `<div class="muted-small" style="padding:12px 4px;">No notes yet. Tap <strong>+</strong> to post a family note.</div>`
      : state.notes
          .map(
            (n) => `
        <article class="sticky-card sticky-${esc(n.color || "amber")}">
          <div class="sticky-text">${esc(n.text)}</div>
          <div class="sticky-meta">
            <span>${n.pinned ? "📌 " : ""}${esc(n.author || "Family")}</span>
            <div class="sticky-actions">
              <button type="button" data-pin-note="${esc(n.id)}" title="Pin/Unpin">${n.pinned ? "Unpin" : "Pin"}</button>
              <button type="button" data-del-note="${esc(n.id)}" title="Delete">Delete</button>
            </div>
          </div>
        </article>`
          )
          .join("");

  bodyEl.innerHTML = `<div class="notes-wrap">${composerHtml}<div class="notes-list">${notesHtml}</div></div>`;

  bodyEl.querySelectorAll(".note-dot").forEach((dot) => {
    dot.addEventListener("click", () => {
      state.ui.noteColor = dot.dataset.color;
      bodyEl.querySelectorAll(".note-dot").forEach((d) => d.classList.toggle("active", d === dot));
    });
  });

  bodyEl.querySelector("#noteComposerForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = bodyEl.querySelector("#noteTextInput").value.trim();
    const author = bodyEl.querySelector("#noteAuthorInput").value.trim();
    if (!text) return;
    await handlers.addNote(text, author, state.ui.noteColor);
  });

  bodyEl.querySelectorAll("[data-pin-note]").forEach((btn) => {
    btn.addEventListener("click", () => handlers.pinNote(btn.dataset.pinNote));
  });

  bodyEl.querySelectorAll("[data-del-note]").forEach((btn) => {
    btn.addEventListener("click", () => handlers.deleteNote(btn.dataset.delNote));
  });
}

// --- 4. Countdowns ---

function daysUntil(dateStr) {
  const parts = String(dateStr || "").split("-").map(Number);
  if (parts.length !== 3 || parts.some(isNaN)) return null;
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const target = new Date(parts[0], parts[1] - 1, parts[2]);
  return Math.round((target - today) / (1000 * 60 * 60 * 24));
}

function formatShortDate(isoDate) {
  const parts = String(isoDate || "").split("-").map(Number);
  if (parts.length !== 3 || parts.some(isNaN)) return isoDate;
  const d = new Date(parts[0], parts[1] - 1, parts[2]);
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function renderCountdowns(bodyEl, actionsEl, state, handlers) {
  const tools = [];
  if (state.hiddenCountdownCount > 0) {
    tools.push({
      label: "↺",
      title: `Restore ${state.hiddenCountdownCount} hidden calendar trip(s)`,
      onClick: () => handlers.restoreHiddenCountdowns(),
    });
  }
  tools.push({
    label: state.ui.countdownFormOpen ? "−" : "+",
    title: "Add custom countdown",
    onClick: () => {
      state.ui.countdownFormOpen = !state.ui.countdownFormOpen;
      renderCountdowns(bodyEl, actionsEl, state, handlers);
    },
  });
  setHeaderTools(actionsEl, tools);

  const formHtml = state.ui.countdownFormOpen
    ? `
      <form class="countdown-form" id="countdownForm">
        <input id="cdTitleInput" type="text" placeholder="Trip or event (e.g. Dominican Republic)" maxlength="80" required />
        <div class="inline-row">
          <input id="cdDateInput" type="date" required />
          <input id="cdIconInput" type="text" value="✈️" maxlength="4" style="max-width:48px;text-align:center;" />
          <button type="submit" class="btn btn-accent btn-sm">Add</button>
        </div>
      </form>`
    : "";

  const listHtml =
    state.countdowns.length === 0
      ? `<div class="muted-small">No upcoming big trips found yet. Multi-day trips and vacation events on your calendar appear here automatically, or tap <strong>+</strong> to add one.</div>`
      : state.countdowns
          .map((c) => {
            const diff = daysUntil(c.target_date);
            let label = "--";
            let unit = "";
            if (c.in_progress || diff === 0) {
              label = "Now!";
              unit = "";
            } else if (diff !== null && diff < 0) {
              label = `${Math.abs(diff)}d`;
              unit = "ago";
            } else if (diff !== null) {
              label = `${diff}`;
              unit = diff === 1 ? "day" : "days";
            }
            const dateRange =
              c.end_date && c.end_date !== c.target_date
                ? `${formatShortDate(c.target_date)} – ${formatShortDate(c.end_date)}`
                : formatShortDate(c.target_date);
            const sourceTag = c.source === "calendar" ? " • Cal" : "";
            const removeTitle = c.source === "calendar" ? "Hide from Countdowns" : "Remove";
            return `
              <div class="countdown-item">
                <div class="countdown-left">
                  <span class="countdown-emoji">${esc(c.icon || "✈️")}</span>
                  <div style="min-width:0;">
                    <div class="countdown-title" title="${esc(c.title)}">${esc(c.title)}</div>
                    <div class="countdown-date">${esc(dateRange)}${sourceTag}</div>
                  </div>
                </div>
                <div class="countdown-days-box">
                  <div>
                    <div class="countdown-num">${esc(label)}</div>
                    ${unit ? `<div class="countdown-unit">${unit}</div>` : ""}
                  </div>
                  <button type="button" class="widget-mini-btn" data-del-cd="${esc(c.id)}" title="${removeTitle}">×</button>
                </div>
              </div>`;
          })
          .join("");

  bodyEl.innerHTML = `
    <div class="countdown-wrap">
      ${formHtml}
      <div class="countdown-list">${listHtml}</div>
    </div>
  `;

  bodyEl.querySelector("#countdownForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const title = bodyEl.querySelector("#cdTitleInput").value.trim();
    const targetDate = bodyEl.querySelector("#cdDateInput").value;
    const icon = bodyEl.querySelector("#cdIconInput").value.trim() || "✈️";
    if (!title || !targetDate) return;
    await handlers.addCountdown(title, targetDate, icon);
  });

  bodyEl.querySelectorAll("[data-del-cd]").forEach((btn) => {
    btn.addEventListener("click", () => handlers.deleteCountdown(btn.dataset.delCd));
  });
}

// --- 4b. Live Family Calendar (Day / Week / Month / Year Zoom) ---

function toIsoDate(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function parseIsoDate(iso) {
  const [y, m, d] = String(iso || "").split("-").map(Number);
  return new Date(y, (m || 1) - 1, d || 1);
}

function addDays(d, n) {
  const copy = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  copy.setDate(copy.getDate() + n);
  return copy;
}

function formatAgendaDayHeader(isoDate) {
  const target = parseIsoDate(isoDate);
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const diff = Math.round((target - today) / (1000 * 60 * 60 * 24));
  if (diff === 0) return "Today";
  if (diff === 1) return "Tomorrow";
  if (diff === -1) return "Yesterday";
  return target.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}

function eventsOnDay(events, dayIso) {
  return events.filter((ev) => ev.start_date <= dayIso && ev.end_date >= dayIso);
}

function renderEventRow(ev, is24) {
  const timeText = is24 ? ev.time_24h : ev.time_12h;
  const spanBadge =
    ev.duration_days > 1
      ? `<span class="cal-span-badge">${ev.duration_days}d</span>`
      : "";
  return `
    <div class="cal-event-row">
      <span class="cal-color-bar" style="background:${esc(ev.color || "#38bdf8")}"></span>
      <div class="cal-event-main">
        <div class="cal-event-title">${esc(ev.title)} ${spanBadge}</div>
        ${ev.location ? `<div class="cal-event-loc">📍 ${esc(ev.location)}</div>` : ""}
      </div>
      <div class="cal-event-time">${esc(timeText)}</div>
    </div>
  `;
}

function getWeekStartSunday(d) {
  const copy = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  copy.setDate(copy.getDate() - copy.getDay());
  return copy;
}

function getEventMinutes(ev) {
  if (typeof ev.start_min === "number" && typeof ev.end_min === "number") {
    return { startMin: ev.start_min, endMin: ev.end_min };
  }
  const s = new Date(ev.start_iso);
  const e = new Date(ev.end_iso);
  const startMin = isNaN(s) ? 9 * 60 : s.getHours() * 60 + s.getMinutes();
  let endMin = isNaN(e) ? startMin + 60 : e.getHours() * 60 + e.getMinutes();
  if (endMin <= startMin) endMin = Math.min(24 * 60, startMin + 45);
  return { startMin, endMin };
}

function formatHourAxis(hour, is24) {
  if (is24) return `${String(hour).padStart(2, "0")}:00`;
  if (hour === 0) return "12 AM";
  if (hour < 12) return `${hour} AM`;
  if (hour === 12) return "12 PM";
  return `${hour - 12} PM`;
}

function layoutDayTimedEvents(dayEvents) {
  const items = dayEvents
    .map((ev) => {
      const { startMin, endMin } = getEventMinutes(ev);
      return { ev, startMin, endMin: Math.max(startMin + 25, endMin), col: 0, colCount: 1 };
    })
    .sort((a, b) => a.startMin - b.startMin || b.endMin - a.endMin);

  // Greedy lane assignment within overlapping clusters
  let cluster = [];
  let clusterEnd = -1;

  const finalizeCluster = (grp) => {
    if (!grp.length) return;
    const laneEnds = [];
    for (const item of grp) {
      let placed = false;
      for (let i = 0; i < laneEnds.length; i++) {
        if (laneEnds[i] <= item.startMin) {
          item.col = i;
          laneEnds[i] = item.endMin;
          placed = true;
          break;
        }
      }
      if (!placed) {
        item.col = laneEnds.length;
        laneEnds.push(item.endMin);
      }
    }
    const total = Math.max(1, laneEnds.length);
    for (const item of grp) item.colCount = total;
  };

  for (const item of items) {
    if (cluster.length && item.startMin >= clusterEnd) {
      finalizeCluster(cluster);
      cluster = [];
      clusterEnd = -1;
    }
    cluster.push(item);
    clusterEnd = Math.max(clusterEnd, item.endMin);
  }
  finalizeCluster(cluster);
  return items;
}

export function renderCalendar(bodyEl, actionsEl, state, handlers) {
  setHeaderTools(actionsEl, [
    { label: "↻", title: "Refresh calendar now", onClick: () => handlers.refreshCalendar(true) },
  ]);

  const cal = state.calendar;
  if (!cal) {
    bodyEl.innerHTML = `<div class="muted-small" style="padding-top:10px;">Loading calendar events…</div>`;
    return;
  }

  if (!cal.configured) {
    bodyEl.innerHTML = `
      <div class="preview-wrap">
        <div class="muted-small">No calendars configured yet. Add an <code>.ics</code> URL under <code>calendars:</code> in <code>config.yaml</code>.</div>
      </div>
    `;
    return;
  }

  if (!cal.ok) {
    bodyEl.innerHTML = `
      <div class="preview-wrap">
        <div class="muted-small">Could not load calendar feed: ${esc(cal.error || "Unknown error")}</div>
        <button class="btn btn-surface btn-sm" id="retryCalBtn" type="button">Try Again</button>
      </div>
    `;
    bodyEl.querySelector("#retryCalBtn")?.addEventListener("click", () => handlers.refreshCalendar(true));
    return;
  }

  const now = new Date();
  const todayDate = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const todayIso = toIsoDate(todayDate);

  const zoom = state.ui.calendarZoom || "week";
  if (!state.ui.calendarAnchor) state.ui.calendarAnchor = todayIso;
  if (!state.ui.calendarSelectedDay) state.ui.calendarSelectedDay = todayIso;

  const anchor = parseIsoDate(state.ui.calendarAnchor);
  const events = cal.events || [];
  const is24 = state.settings.time_format === "24h";

  let periodLabel = "";
  let contentHtml = "";
  let weekAutoScrollPx = null;

  if (zoom === "day") {
    const dayIso = toIsoDate(anchor);
    periodLabel = anchor.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
    const dayEvents = eventsOnDay(events, dayIso);
    contentHtml =
      dayEvents.length === 0
        ? `<div class="muted-small" style="padding:10px 2px;">Nothing scheduled for ${esc(periodLabel)}.</div>`
        : `<div class="cal-day-events">${dayEvents.map((ev) => renderEventRow(ev, is24)).join("")}</div>`;
  } else if (zoom === "week") {
    const weekStart = getWeekStartSunday(anchor);
    const weekEnd = addDays(weekStart, 6);
    periodLabel = `${weekStart.toLocaleDateString(undefined, { month: "short", day: "numeric" })} – ${weekEnd.toLocaleDateString(undefined, { month: "short", day: "numeric" })}`;

    const weekDays = [];
    let minHour = 7;
    let maxHour = 21;
    let hasAllDay = false;

    for (let i = 0; i < 7; i++) {
      const d = addDays(weekStart, i);
      const dIso = toIsoDate(d);
      const dayEvs = eventsOnDay(events, dIso);
      const allDayEvs = dayEvs.filter((ev) => ev.all_day || ev.duration_days > 1);
      const timedEvs = dayEvs.filter((ev) => !ev.all_day && ev.duration_days <= 1);
      if (allDayEvs.length > 0) hasAllDay = true;
      for (const ev of timedEvs) {
        const { startMin, endMin } = getEventMinutes(ev);
        minHour = Math.min(minHour, Math.floor(startMin / 60));
        maxHour = Math.max(maxHour, Math.ceil(endMin / 60));
      }
      weekDays.push({
        date: d,
        iso: dIso,
        dow: d.toLocaleDateString(undefined, { weekday: "short" }),
        num: d.getDate(),
        isToday: dIso === todayIso,
        allDayEvs,
        timedItems: layoutDayTimedEvents(timedEvs),
      });
    }

    minHour = Math.max(0, minHour);
    maxHour = Math.min(24, Math.max(minHour + 8, maxHour));
    const totalHours = maxHour - minHour;
    const HOUR_PX = 42;
    const gridHeightPx = totalHours * HOUR_PX;

    const headerCells = weekDays
      .map(
        (d) => `
        <button type="button" class="cal-wk-day-hdr ${d.isToday ? "is-today" : ""}" data-cal-open-day="${d.iso}" title="Open Day view">
          <span class="cal-wk-dow">${esc(d.dow)}</span>
          <span class="cal-wk-num">${d.num}</span>
        </button>`
      )
      .join("");

    const allDayRowHtml = hasAllDay
      ? `
        <div class="cal-wk-allday-row">
          <div class="cal-wk-gutter-label">All day</div>
          ${weekDays
            .map(
              (d) => `
              <div class="cal-wk-allday-cell ${d.isToday ? "is-today" : ""}">
                ${d.allDayEvs
                  .slice(0, 2)
                  .map(
                    (ev) => `
                    <button type="button" class="cal-wk-allday-pill" data-cal-ev-id="${esc(ev.id)}"
                      style="--ev-color:${esc(ev.color || "#38bdf8")}" title="${esc(ev.title)}">
                      ${esc(ev.title)}
                    </button>`
                  )
                  .join("")}
                ${d.allDayEvs.length > 2 ? `<div class="cal-wk-more">+${d.allDayEvs.length - 2}</div>` : ""}
              </div>`
            )
            .join("")}
        </div>`
      : "";

    const hourLabelsHtml = [];
    const hourLinesHtml = [];
    for (let h = minHour; h < maxHour; h++) {
      const top = (h - minHour) * HOUR_PX;
      hourLabelsHtml.push(
        `<div class="cal-wk-hour-label" style="top:${top}px">${esc(formatHourAxis(h, is24))}</div>`
      );
      hourLinesHtml.push(`<div class="cal-wk-hour-line" style="top:${top}px"></div>`);
    }

    const nowMins = now.getHours() * 60 + now.getMinutes();
    const nowInBounds = nowMins >= minHour * 60 && nowMins <= maxHour * 60;
    const nowTopPx = ((nowMins - minHour * 60) / 60) * HOUR_PX;

    const dayColsHtml = weekDays
      .map((d) => {
        const blocks = d.timedItems
          .map(({ ev, startMin, endMin, col, colCount }) => {
            const top = ((startMin - minHour * 60) / 60) * HOUR_PX;
            const height = Math.max(20, ((endMin - startMin) / 60) * HOUR_PX - 2);
            const widthPct = 100 / colCount;
            const leftPct = col * widthPct;
            const timeTxt = is24 ? ev.time_24h : ev.time_12h;
            return `
              <button type="button" class="cal-wk-event" data-cal-ev-id="${esc(ev.id)}"
                style="top:${top}px;height:${height}px;left:${leftPct}%;width:calc(${widthPct}% - 2px);--ev-color:${esc(ev.color || "#38bdf8")}"
                title="${esc(`${ev.title} • ${timeTxt}${ev.location ? " • " + ev.location : ""}`)}">
                <span class="cal-wk-ev-title">${esc(ev.title)}</span>
                ${height >= 30 ? `<span class="cal-wk-ev-time">${esc(timeTxt)}</span>` : ""}
              </button>`;
          })
          .join("");

        const nowLine =
          d.isToday && nowInBounds
            ? `<div class="cal-wk-now-line" style="top:${nowTopPx}px"></div>`
            : "";

        return `
          <div class="cal-wk-day-col ${d.isToday ? "is-today" : ""}" style="height:${gridHeightPx}px">
            ${hourLinesHtml.join("")}
            ${nowLine}
            ${blocks}
          </div>`;
      })
      .join("");

    const selectedEv = state.ui.calendarSelectedEventId
      ? events.find((e) => e.id === state.ui.calendarSelectedEventId)
      : null;

    const detailBannerHtml = selectedEv
      ? `
        <div class="cal-wk-detail-bar">
          <div class="cal-wk-detail-text">
            <strong>${esc(selectedEv.title)}</strong>
            <span>${esc(formatAgendaDayHeader(selectedEv.start_date))} • ${esc(is24 ? selectedEv.time_24h : selectedEv.time_12h)}${selectedEv.location ? ` • 📍 ${esc(selectedEv.location)}` : ""}</span>
          </div>
          <button type="button" class="widget-mini-btn" id="calCloseDetailBtn" title="Dismiss">×</button>
        </div>`
      : "";

    const focusHour = Math.max(minHour, Math.min(maxHour - 4, now.getHours() >= 7 && now.getHours() <= 20 ? now.getHours() - 1 : 8));
    weekAutoScrollPx = Math.max(0, (focusHour - minHour) * HOUR_PX);

    contentHtml = `
      <div class="cal-week-shell">
        <div class="cal-wk-header-row">
          <div class="cal-wk-gutter-corner"></div>
          ${headerCells}
        </div>
        ${allDayRowHtml}
        <div class="cal-wk-scroll" id="calWeekScroll">
          <div class="cal-wk-body-grid" style="height:${gridHeightPx}px">
            <div class="cal-wk-time-gutter" style="height:${gridHeightPx}px">
              ${hourLabelsHtml.join("")}
            </div>
            ${dayColsHtml}
          </div>
        </div>
        ${detailBannerHtml}
      </div>
    `;
  } else if (zoom === "month") {
    const year = anchor.getFullYear();
    const month = anchor.getMonth();
    periodLabel = anchor.toLocaleDateString(undefined, { month: "long", year: "numeric" });

    const firstDay = new Date(year, month, 1);
    const startDow = firstDay.getDay();
    const daysInMonth = new Date(year, month + 1, 0).getDate();

    let selIso = state.ui.calendarSelectedDay;
    const selDate = parseIsoDate(selIso);
    if (selDate.getFullYear() !== year || selDate.getMonth() !== month) {
      selIso = todayDate.getFullYear() === year && todayDate.getMonth() === month ? todayIso : toIsoDate(firstDay);
      state.ui.calendarSelectedDay = selIso;
    }

    const weekdayHeaders = ["S", "M", "T", "W", "T", "F", "S"]
      .map((w) => `<div class="cal-grid-dow">${w}</div>`)
      .join("");

    const cells = [];
    for (let i = 0; i < startDow; i++) {
      cells.push(`<div class="cal-grid-cell is-empty"></div>`);
    }
    for (let dayNum = 1; dayNum <= daysInMonth; dayNum++) {
      const cellDate = new Date(year, month, dayNum);
      const cellIso = toIsoDate(cellDate);
      const dayEvs = eventsOnDay(events, cellIso);
      const dots = dayEvs
        .slice(0, 3)
        .map((ev) => `<span class="cal-mini-dot" style="background:${esc(ev.color || "#38bdf8")}"></span>`)
        .join("");
      const cls = [
        "cal-grid-cell",
        cellIso === todayIso ? "is-today" : "",
        cellIso === selIso ? "is-selected" : "",
        dayEvs.length > 0 ? "has-events" : "",
      ]
        .filter(Boolean)
        .join(" ");
      cells.push(`
        <button type="button" class="${cls}" data-cal-day="${cellIso}">
          <span class="cal-cell-num">${dayNum}</span>
          <span class="cal-cell-dots">${dots}</span>
        </button>
      `);
    }

    const selEvents = eventsOnDay(events, selIso);
    const selLabel = formatAgendaDayHeader(selIso);
    const selListHtml =
      selEvents.length === 0
        ? `<div class="muted-small" style="padding:4px 2px;">No events on ${esc(selLabel)}.</div>`
        : selEvents.map((ev) => renderEventRow(ev, is24)).join("");

    contentHtml = `
      <div class="cal-month-grid">
        ${weekdayHeaders}
        ${cells.join("")}
      </div>
      <div class="cal-month-detail">
        <div class="cal-day-header ${selIso === todayIso ? "is-today" : ""}">${esc(selLabel)}</div>
        <div class="cal-day-events">${selListHtml}</div>
      </div>
    `;
  } else {
    // Full-fill 12-month Year view starting from anchor's month
    const startYear = anchor.getFullYear();
    const startMonth = anchor.getMonth();
    const endMonthDate = new Date(startYear, startMonth + 11, 1);
    periodLabel = `${new Date(startYear, startMonth, 1).toLocaleDateString(undefined, { month: "short", year: "2-digit" })} – ${endMonthDate.toLocaleDateString(undefined, { month: "short", year: "2-digit" })}`;

    const tiles = [];
    for (let offset = 0; offset < 12; offset++) {
      const mStart = new Date(startYear, startMonth + offset, 1);
      const mEnd = new Date(startYear, startMonth + offset + 1, 0);
      const mStartIso = toIsoDate(mStart);
      const mEndIso = toIsoDate(mEnd);
      const mEvents = events.filter((ev) => ev.start_date <= mEndIso && ev.end_date >= mStartIso);
      const isCurMonth = mStart.getFullYear() === todayDate.getFullYear() && mStart.getMonth() === todayDate.getMonth();

      // Surface multi-day trips first, deduplicating repeating event titles so each tile stays varied
      const seenTitles = new Set();
      const highlights = [];
      for (const ev of [...mEvents].sort((a, b) => (b.duration_days || 1) - (a.duration_days || 1))) {
        const key = ev.title.toLowerCase().trim();
        if (seenTitles.has(key)) continue;
        seenTitles.add(key);
        highlights.push(ev);
        if (highlights.length >= 3) break;
      }

      const highlightHtml =
        highlights.length > 0
          ? highlights
              .map(
                (h) =>
                  `<div class="cal-year-item ${h.duration_days >= 3 ? "is-trip" : ""}" title="${esc(h.title)}">${h.duration_days >= 3 ? "★ " : "• "}${esc(h.title)}</div>`
              )
              .join("")
          : `<div class="cal-year-empty">No events</div>`;

      tiles.push(`
        <button type="button" class="cal-year-tile ${isCurMonth ? "is-today" : ""}" data-cal-month="${mStartIso}">
          <div class="cal-year-tile-top">
            <span class="cal-year-month">${esc(mStart.toLocaleDateString(undefined, { month: "short" }))} <small>${mStart.getFullYear()}</small></span>
            <span class="cal-year-count">${mEvents.length}</span>
          </div>
          <div class="cal-year-items">${highlightHtml}</div>
        </button>
      `);
    }
    contentHtml = `<div class="cal-year-grid">${tiles.join("")}</div>`;
  }

  bodyEl.innerHTML = `
    <div class="cal-wrap">
      <div class="cal-toolbar">
        <div class="cal-zoom-group" role="tablist" aria-label="Calendar zoom">
          ${["day", "week", "month", "year"]
            .map(
              (z) => `
              <button type="button" class="cal-zoom-btn ${zoom === z ? "active" : ""}" data-cal-zoom="${z}">
                ${z[0].toUpperCase() + z.slice(1)}
              </button>`
            )
            .join("")}
        </div>
        <div class="cal-nav-group">
          <button type="button" class="cal-nav-btn" data-cal-nav="-1" title="Previous">‹</button>
          <button type="button" class="cal-nav-today" data-cal-nav="0" title="Jump to today">${esc(periodLabel)}</button>
          <button type="button" class="cal-nav-btn" data-cal-nav="1" title="Next">›</button>
        </div>
      </div>
      <div class="cal-content cal-zoom-${zoom}">${contentHtml}</div>
    </div>
  `;

  if (weekAutoScrollPx !== null) {
    const scrollEl = bodyEl.querySelector("#calWeekScroll");
    if (scrollEl) scrollEl.scrollTop = weekAutoScrollPx;
  }

  bodyEl.querySelectorAll("[data-cal-zoom]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.ui.calendarZoom = btn.dataset.calZoom;
      state.ui.calendarSelectedEventId = null;
      renderCalendar(bodyEl, actionsEl, state, handlers);
    });
  });

  bodyEl.querySelectorAll("[data-cal-nav]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const dir = Number(btn.dataset.calNav);
      state.ui.calendarSelectedEventId = null;
      if (dir === 0) {
        state.ui.calendarAnchor = todayIso;
        state.ui.calendarSelectedDay = todayIso;
      } else if (zoom === "day") {
        state.ui.calendarAnchor = toIsoDate(addDays(anchor, dir));
      } else if (zoom === "week") {
        state.ui.calendarAnchor = toIsoDate(addDays(anchor, dir * 7));
      } else if (zoom === "month") {
        state.ui.calendarAnchor = toIsoDate(new Date(anchor.getFullYear(), anchor.getMonth() + dir, 1));
      } else {
        state.ui.calendarAnchor = toIsoDate(new Date(anchor.getFullYear(), anchor.getMonth() + dir * 12, 1));
      }
      renderCalendar(bodyEl, actionsEl, state, handlers);
    });
  });

  bodyEl.querySelectorAll("[data-cal-open-day]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.ui.calendarAnchor = btn.dataset.calOpenDay;
      state.ui.calendarSelectedDay = btn.dataset.calOpenDay;
      state.ui.calendarZoom = "day";
      state.ui.calendarSelectedEventId = null;
      renderCalendar(bodyEl, actionsEl, state, handlers);
    });
  });

  bodyEl.querySelectorAll("[data-cal-ev-id]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.ui.calendarSelectedEventId =
        state.ui.calendarSelectedEventId === btn.dataset.calEvId ? null : btn.dataset.calEvId;
      renderCalendar(bodyEl, actionsEl, state, handlers);
    });
  });

  bodyEl.querySelector("#calCloseDetailBtn")?.addEventListener("click", () => {
    state.ui.calendarSelectedEventId = null;
    renderCalendar(bodyEl, actionsEl, state, handlers);
  });

  bodyEl.querySelectorAll("[data-cal-day]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.ui.calendarSelectedDay = btn.dataset.calDay;
      renderCalendar(bodyEl, actionsEl, state, handlers);
    });
  });

  bodyEl.querySelectorAll("[data-cal-month]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.ui.calendarAnchor = btn.dataset.calMonth;
      state.ui.calendarSelectedDay = btn.dataset.calMonth;
      state.ui.calendarZoom = "month";
      state.ui.calendarSelectedEventId = null;
      renderCalendar(bodyEl, actionsEl, state, handlers);
    });
  });
}

// --- 5. Daily Joke & Trivia ---

export function renderDaily(bodyEl, actionsEl, state, handlers) {
  setHeaderTools(actionsEl, [
    { label: "↻", title: "Get another joke & trivia", onClick: () => handlers.refreshDaily(true) },
  ]);

  const d = state.daily;
  if (!d) {
    bodyEl.innerHTML = `<div class="muted-small" style="padding-top:12px;">Loading today's joke &amp; trivia…</div>`;
    return;
  }

  const tab = state.ui.dailyTab || "joke";

  let cardHtml = "";
  if (tab === "joke") {
    const revealed = state.ui.jokeRevealed;
    cardHtml = `
      <div class="daily-card">
        <div class="daily-category">Joke of the Day</div>
        <div class="daily-prompt">${esc(d.joke.setup)}</div>
        ${
          revealed
            ? `<div class="daily-reveal-box">${esc(d.joke.punchline)}</div>`
            : `<button type="button" class="btn btn-accent btn-sm" id="revealJokeBtn" style="align-self:flex-start;">Tap to Reveal Punchline</button>`
        }
      </div>`;
  } else {
    const picked = state.ui.triviaPicked;
    const trivia = d.trivia;
    const choicesHtml = (trivia.choices || [])
      .map((choice) => {
        let cls = "";
        if (picked !== null) {
          if (choice === trivia.answer) cls = "correct";
          else if (choice === picked) cls = "wrong";
        }
        return `<button type="button" class="trivia-choice ${cls}" data-choice="${esc(choice)}">${esc(choice)}</button>`;
      })
      .join("");

    cardHtml = `
      <div class="daily-card">
        <div class="daily-category">Daily Trivia • ${esc(trivia.category || "General")}</div>
        <div class="daily-prompt">${esc(trivia.question)}</div>
        <div class="trivia-choices">${choicesHtml}</div>
      </div>`;
  }

  bodyEl.innerHTML = `
    <div class="daily-wrap">
      <div class="seg-tabs">
        <button type="button" class="seg-tab ${tab === "joke" ? "active" : ""}" data-tab="joke">😄 Joke</button>
        <button type="button" class="seg-tab ${tab === "trivia" ? "active" : ""}" data-tab="trivia">🧠 Trivia</button>
      </div>
      ${cardHtml}
    </div>
  `;

  bodyEl.querySelectorAll(".seg-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.ui.dailyTab = btn.dataset.tab;
      renderDaily(bodyEl, actionsEl, state, handlers);
    });
  });

  bodyEl.querySelector("#revealJokeBtn")?.addEventListener("click", () => {
    state.ui.jokeRevealed = true;
    renderDaily(bodyEl, actionsEl, state, handlers);
  });

  bodyEl.querySelectorAll(".trivia-choice").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.ui.triviaPicked = btn.dataset.choice;
      renderDaily(bodyEl, actionsEl, state, handlers);
    });
  });
}

// --- 6. Compact System Status ---

export function renderSystemStatus(bodyEl, actionsEl, state, handlers) {
  setHeaderTools(actionsEl, [
    { label: "↻", title: "Refresh status", onClick: () => handlers.refreshSystemStatus() },
  ]);

  const sys = state.systemStatus;
  if (!sys) {
    bodyEl.innerHTML = `<div class="muted-small">Checking appliance health…</div>`;
    return;
  }

  const selectedId = state.ui.selectedStatusId || "host";
  const selectedItem = sys.items.find((i) => i.id === selectedId) || sys.items[0];

  const pillsHtml = sys.items
    .map(
      (item) => `
      <button type="button" class="sys-pill" data-sys-id="${esc(item.id)}" title="${esc(item.detail)}">
        <span class="sys-dot dot-${esc(item.level)}"></span>
        <span>${esc(item.label)}</span>
      </button>`
    )
    .join("");

  bodyEl.innerHTML = `
    <div class="sys-wrap">
      <div class="sys-dots-grid">${pillsHtml}</div>
      <div class="sys-detail-line">
        <strong>${esc(selectedItem.label)}:</strong> ${esc(selectedItem.detail)}
        ${sys.disk_free_pct != null ? ` • Disk ${sys.disk_free_pct}% free` : ""}
      </div>
    </div>
  `;

  bodyEl.querySelectorAll("[data-sys-id]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.ui.selectedStatusId = btn.dataset.sysId;
      renderSystemStatus(bodyEl, actionsEl, state, handlers);
    });
  });
}

// --- 7. To-Do List ---

export function renderTodos(bodyEl, actionsEl, state, handlers) {
  const hasDone = state.todos.some((t) => t.done);
  setHeaderTools(
    actionsEl,
    hasDone
      ? [{ label: "🧹", title: "Clear completed", onClick: () => handlers.clearCompletedTodos() }]
      : []
  );

  const itemsHtml =
    state.todos.length === 0
      ? `<div class="muted-small" style="padding:8px 2px;">All clear! Add a quick family to-do above.</div>`
      : state.todos
          .map(
            (t) => `
        <div class="todo-item ${t.done ? "done" : ""}" data-toggle-todo="${esc(t.id)}">
          <div class="todo-left">
            <span class="todo-check">${t.done ? "✓" : ""}</span>
            <span class="todo-text">${esc(t.text)}</span>
          </div>
          <button type="button" class="widget-mini-btn" data-del-todo="${esc(t.id)}" title="Delete">×</button>
        </div>`
          )
          .join("");

  bodyEl.innerHTML = `
    <div class="todo-wrap">
      <form class="todo-add-row" id="todoAddForm">
        <input id="todoInput" type="text" placeholder="Add to-do item…" maxlength="200" required />
        <button class="btn btn-accent btn-sm" type="submit">Add</button>
      </form>
      <div class="todo-list">${itemsHtml}</div>
    </div>
  `;

  bodyEl.querySelector("#todoAddForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = bodyEl.querySelector("#todoInput");
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    await handlers.addTodo(text);
  });

  bodyEl.querySelectorAll("[data-toggle-todo]").forEach((row) => {
    row.addEventListener("click", (e) => {
      if (e.target.closest("[data-del-todo]")) return;
      handlers.toggleTodo(row.dataset.toggleTodo);
    });
  });

  bodyEl.querySelectorAll("[data-del-todo]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      handlers.deleteTodo(btn.dataset.delTodo);
    });
  });
}

// --- 8. Live Family Photos (iCloud Shared Album) ---

export function renderPhotos(bodyEl, actionsEl, state, handlers) {
  const fitMode = state.ui.photoFitMode || "contain";
  setHeaderTools(actionsEl, [
    {
      label: fitMode === "cover" ? "⊡" : "⤢",
      title: fitMode === "cover" ? "Switch to Fit (full photo)" : "Switch to Fill (crop to frame)",
      onClick: () => {
        state.ui.photoFitMode = fitMode === "cover" ? "contain" : "cover";
        renderPhotos(bodyEl, actionsEl, state, handlers);
      },
    },
    {
      label: "↻",
      title: "Sync album now",
      onClick: () => handlers.refreshPhotos(true),
    },
  ]);

  const p = state.photos;
  if (!p) {
    bodyEl.innerHTML = `<div class="muted-small" style="padding-top:10px;">Syncing Apple Shared Album…</div>`;
    return;
  }

  if (!p.configured) {
    bodyEl.innerHTML = `
      <div class="preview-wrap">
        <div class="photo-frame-preview">
          <div style="font-size:30px;">🖼️</div>
          <strong>Apple Shared Photo Album</strong>
          <span class="preview-sub">Add <code>icloud_shared_album_url</code> in <code>config.yaml</code></span>
        </div>
      </div>
    `;
    return;
  }

  if (!p.ok) {
    bodyEl.innerHTML = `
      <div class="preview-wrap">
        <div class="muted-small">Could not load shared album: ${esc(p.error || "Unknown error")}</div>
        <button class="btn btn-surface btn-sm" id="retryPhotosBtn" type="button">Try Again</button>
      </div>
    `;
    bodyEl.querySelector("#retryPhotosBtn")?.addEventListener("click", () => handlers.refreshPhotos(true));
    return;
  }

  const list = p.photos || [];
  if (list.length === 0) {
    bodyEl.innerHTML = `
      <div class="preview-wrap">
        <div class="photo-frame-preview">
          <div style="font-size:28px;">📷</div>
          <strong>${esc(p.album_title || "Family Photos")}</strong>
          <span class="preview-sub">No photos in this shared album yet. Add photos in Apple Photos and tap ↻.</span>
        </div>
      </div>
    `;
    return;
  }

  const idx = ((state.ui.photoIndex || 0) % list.length + list.length) % list.length;
  state.ui.photoIndex = idx;
  const current = list[idx];
  const dateLabel = current.date ? formatShortDate(current.date) + ", " + current.date.slice(0, 4) : "";
  const metaText = [current.caption, dateLabel || p.album_title].filter(Boolean).join(" • ");
  const paused = Boolean(state.ui.photoPaused);

  bodyEl.innerHTML = `
    <div class="photo-stage">
      <div class="photo-backdrop" style="background-image:url('${esc(current.image_url)}')"></div>
      <img class="photo-img fit-${fitMode}" src="${esc(current.image_url)}" alt="${esc(current.caption || p.album_title || "Family photo")}" />
      <div class="photo-overlay">
        <div class="photo-caption-group">
          <span class="photo-caption">${esc(metaText)}</span>
          <span class="photo-counter">${idx + 1} / ${list.length}</span>
        </div>
        ${
          list.length > 1
            ? `
          <div class="photo-controls">
            <button type="button" class="photo-ctrl-btn" data-photo-nav="-1" title="Previous">‹</button>
            <button type="button" class="photo-ctrl-btn" data-photo-pause title="${paused ? "Resume slideshow" : "Pause slideshow"}">${paused ? "▶" : "⏸"}</button>
            <button type="button" class="photo-ctrl-btn" data-photo-nav="1" title="Next">›</button>
          </div>`
            : ""
        }
      </div>
    </div>
  `;

  bodyEl.querySelectorAll("[data-photo-nav]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      handlers.stepPhoto(Number(btn.dataset.photoNav));
    });
  });

  bodyEl.querySelector("[data-photo-pause]")?.addEventListener("click", (e) => {
    e.stopPropagation();
    state.ui.photoPaused = !state.ui.photoPaused;
    renderPhotos(bodyEl, actionsEl, state, handlers);
  });
}

// --- 9. Live Now Playing (Google Home Speakers) ---

function formatTrackSec(sec) {
  if (typeof sec !== "number" || !isFinite(sec) || sec < 0) return "0:00";
  const total = Math.floor(sec);
  const mins = Math.floor(total / 60);
  const rem = total % 60;
  return `${mins}:${String(rem).padStart(2, "0")}`;
}

export function renderMusic(bodyEl, actionsEl, state, handlers) {
  setHeaderTools(actionsEl, [
    { label: "↻", title: "Rescan speakers", onClick: () => handlers.refreshSpeakers(true) },
  ]);

  const data = state.speakers;
  if (!data) {
    bodyEl.innerHTML = `<div class="muted-small" style="padding-top:8px;">Looking for Google Home speakers on Wi-Fi…</div>`;
    return;
  }

  if (!data.configured) {
    bodyEl.innerHTML = `
      <div class="music-idle">
        <div class="muted-small">Enable <code>integrations.google_home</code> in <code>config.yaml</code> to discover speakers on your LAN.</div>
      </div>
    `;
    return;
  }

  const list = data.speakers || [];
  if (list.length === 0) {
    bodyEl.innerHTML = `
      <div class="music-idle">
        <div class="music-idle-icon">🔊</div>
        <div>
          <strong>${data.discovering ? "Scanning Wi-Fi for speakers…" : "No Google Home speakers found"}</strong>
          <div class="muted-small">${esc(data.error || "Make sure Hearth is on the same Wi-Fi network as your Google Home.")}</div>
        </div>
      </div>
    `;
    return;
  }

  // Pick selected speaker (auto-follow an actively playing speaker if user hasn't pinned another)
  let active = list.find((s) => s.id === state.ui.selectedSpeakerId);
  if (!active || (!active.is_active && list[0].is_active)) {
    active = list[0];
    state.ui.selectedSpeakerId = active.id;
  }

  const selectorHtml =
    list.length > 1
      ? `
        <div class="music-speaker-tabs">
          ${list
            .map(
              (s) => `
              <button type="button" class="music-spk-tab ${s.id === active.id ? "active" : ""}" data-select-spk="${esc(s.id)}">
                <span class="sys-dot ${s.is_playing ? "dot-green" : "dot-idle"}"></span>
                <span>${esc(s.name)}</span>
              </button>`
            )
            .join("")}
        </div>`
      : "";

  const volPct = typeof active.volume === "number" ? Math.round(active.volume * 100) : 0;
  const volSliderHtml = `
    <div class="music-vol-row">
      <button type="button" class="music-btn" data-spk-act="mute" title="${active.muted ? "Unmute" : "Mute"}">${active.muted ? "🔇" : "🔊"}</button>
      <input type="range" class="music-vol-slider" min="0" max="100" step="1" value="${active.muted ? 0 : volPct}"
        style="--vol:${active.muted ? 0 : volPct}%" aria-label="Speaker volume" />
      <span class="music-vol-pct" data-vol-pct>${active.muted ? "Muted" : `${volPct}%`}</span>
    </div>
  `;

  if (!active.is_active) {
    bodyEl.innerHTML = `
      <div class="music-wrap">
        ${selectorHtml}
        <div class="music-idle">
          <div class="music-idle-icon">🎵</div>
          <div class="music-idle-info">
            <div class="music-spk-badge">
              <span class="sys-dot dot-green"></span>
              <strong>${esc(active.name)}</strong>
              <span class="muted-small">• Ready</span>
            </div>
            <div class="muted-small">Nothing playing right now. Start music on ${esc(active.name)} to see it here.</div>
          </div>
        </div>
        ${volSliderHtml}
      </div>
    `;
  } else {
    const pct =
      active.duration && active.current_time != null
        ? Math.max(0, Math.min(100, (active.current_time / active.duration) * 100))
        : 0;

    const artHtml = active.art_url
      ? `<img class="music-art" src="${esc(active.art_url)}" alt="" onerror="this.style.display='none';this.nextElementSibling.style.display='grid';" /><div class="music-art-fallback" style="display:none;">🎵</div>`
      : `<div class="music-art-fallback">🎵</div>`;

    const subtitle = [active.artist, active.album].filter(Boolean).join(" • ") || active.app_name || active.name;

    bodyEl.innerHTML = `
      <div class="music-wrap is-active">
        ${selectorHtml}
        <div class="music-now-row">
          <div class="music-art-wrap">${artHtml}</div>
          <div class="music-meta">
            <div class="music-badges">
              <span class="music-live-pill ${active.is_playing ? "playing" : ""}">${active.is_playing ? "▶ Playing" : "⏸ Paused"}</span>
              <span class="music-app-pill">${esc(active.app_name || active.name)}</span>
              ${list.length === 1 ? `<span class="music-spk-name">${esc(active.name)}</span>` : ""}
            </div>
            <div class="music-title" title="${esc(active.title)}">${esc(active.title || active.app_name || "Playing")}</div>
            <div class="music-artist" title="${esc(subtitle)}">${esc(subtitle)}</div>
          </div>
        </div>
        ${
          active.duration
            ? `
          <div class="music-progress-row">
            <span class="music-time">${formatTrackSec(active.current_time)}</span>
            <div class="music-bar"><div class="music-bar-fill" style="width:${pct.toFixed(1)}%"></div></div>
            <span class="music-time">${formatTrackSec(active.duration)}</span>
          </div>`
            : ""
        }
        <div class="music-controls-row">
          <div class="music-transport">
            <button type="button" class="music-btn" data-spk-act="prev" title="Previous track">⏮</button>
            <button type="button" class="music-btn music-btn-primary" data-spk-act="play_pause" title="${active.is_playing ? "Pause" : "Play"}">${active.is_playing ? "⏸" : "▶"}</button>
            <button type="button" class="music-btn" data-spk-act="next" title="Next track">⏭</button>
          </div>
          ${volSliderHtml}
        </div>
      </div>
    `;
  }

  bodyEl.querySelectorAll("[data-select-spk]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.ui.selectedSpeakerId = btn.dataset.selectSpk;
      renderMusic(bodyEl, actionsEl, state, handlers);
    });
  });

  bodyEl.querySelectorAll("[data-spk-act]").forEach((btn) => {
    btn.addEventListener("click", () => {
      handlers.controlSpeaker(active.id, btn.dataset.spkAct);
    });
  });

  const slider = bodyEl.querySelector(".music-vol-slider");
  const pctLabel = bodyEl.querySelector("[data-vol-pct]");
  if (slider) {
    slider.addEventListener("pointerdown", () => {
      state.ui.draggingVolume = true;
    });
    const endDrag = () => {
      state.ui.draggingVolume = false;
    };
    slider.addEventListener("pointerup", endDrag);
    slider.addEventListener("pointercancel", endDrag);
    slider.addEventListener("input", () => {
      state.ui.draggingVolume = true;
      const v = Number(slider.value);
      slider.style.setProperty("--vol", `${v}%`);
      if (pctLabel) pctLabel.textContent = `${v}%`;
    });
    slider.addEventListener("change", () => {
      state.ui.draggingVolume = false;
      const v = Number(slider.value) / 100;
      handlers.controlSpeaker(active.id, "volume", v);
    });
  }
}

// --- 10. Live Nest Thermostat (Google SDM API) ---

export function renderThermostat(bodyEl, actionsEl, state, handlers) {
  setHeaderTools(actionsEl, [
    { label: "↻", title: "Refresh thermostat", onClick: () => handlers.refreshNest(true) },
  ]);

  const data = state.nest;
  if (!data) {
    bodyEl.innerHTML = `<div class="muted-small" style="padding-top:8px;">Checking Nest Thermostat…</div>`;
    return;
  }

  if (!data.configured) {
    bodyEl.innerHTML = `
      <div class="nest-setup-box">
        <div class="nest-setup-icon">🌡️</div>
        <strong>Connect Your Nest Thermostat</strong>
        <p class="muted-small">
          Add <code>project_id</code>, <code>client_id</code>, and <code>client_secret</code> under
          <code>integrations.nest</code> in <code>config.yaml</code>, then tap <strong>↻</strong>.
        </p>
        <div class="muted-small">Redirect URI: <code>${esc(data.redirect_uri || "http://localhost:8000/api/nest/oauth/callback")}</code></div>
      </div>
    `;
    return;
  }

  if (!data.authorized) {
    bodyEl.innerHTML = `
      <div class="nest-setup-box">
        <div class="nest-setup-icon">🔐</div>
        <strong>One-Click Google Nest Sign-In</strong>
        <p class="muted-small">Credentials found in <code>config.yaml</code>! Approve access to your Nest thermostat to go live.</p>
        <a class="btn btn-accent" href="${esc(data.auth_url || "#")}">Connect Nest Account</a>
      </div>
    `;
    return;
  }

  const list = data.thermostats || [];
  if (list.length === 0) {
    bodyEl.innerHTML = `
      <div class="nest-setup-box">
        <div class="muted-small">${esc(data.error || "Connected, but no Nest thermostats were returned. Check Device Access permissions.")}</div>
        ${data.auth_url ? `<a class="btn btn-surface btn-sm" href="${esc(data.auth_url)}">Re-authorize Nest</a>` : ""}
      </div>
    `;
    return;
  }

  let active = list.find((t) => t.id === state.ui.selectedNestId) || list[0];
  state.ui.selectedNestId = active.id;

  const isC = state.settings.temp_unit === "C";
  const unitLabel = isC ? "°C" : "°F";
  const step = isC ? 0.5 : 1;

  const ambient = isC ? active.ambient_c : active.ambient_f;
  const ambientStr = ambient != null ? `${isC ? ambient.toFixed(1) : Math.round(ambient)}°` : "--";

  const isEco = active.eco_mode === "MANUAL_ECO";
  const mode = active.mode || "OFF";
  const hvac = active.hvac_status || "OFF";

  // Check if user has an in-flight optimistic target temp
  const pending = state.ui.nestPendingTemp?.[active.id];
  let heatVal = isC ? active.heat_c : active.heat_f;
  let coolVal = isC ? active.cool_c : active.cool_f;
  if (pending && pending.mode === mode) {
    if (pending.heat != null) heatVal = pending.heat;
    if (pending.cool != null) coolVal = pending.cool;
  }

  const fmtSet = (v) => (v != null ? (isC ? v.toFixed(1) : Math.round(v)) : "--");

  let stateTone = "idle";
  let statusBadge = "Idle";
  if (hvac === "HEATING") {
    stateTone = "heating";
    statusBadge = "🔥 Heating";
  } else if (hvac === "COOLING") {
    stateTone = "cooling";
    statusBadge = "❄️ Cooling";
  } else if (isEco) {
    stateTone = "eco";
    statusBadge = "🌿 Eco";
  } else if (mode === "OFF") {
    statusBadge = "Off";
  } else {
    statusBadge = `${mode === "HEATCOOL" ? "Heat•Cool" : mode[0] + mode.slice(1).toLowerCase()} • Idle`;
  }

  const tabsHtml =
    list.length > 1
      ? `<div class="music-speaker-tabs">
          ${list
            .map(
              (t) => `
              <button type="button" class="music-spk-tab ${t.id === active.id ? "active" : ""}" data-select-nest="${esc(t.id)}">
                ${esc(t.name)}
              </button>`
            )
            .join("")}
        </div>`
      : "";

  let targetControlHtml = "";
  if (isEco) {
    targetControlHtml = `
      <div class="nest-target-row">
        <div class="nest-target-center">
          <span class="nest-target-label">Eco Range</span>
          <span class="nest-target-val">${fmtSet(active.eco_heat_f)}° – ${fmtSet(active.eco_cool_f)}°</span>
        </div>
      </div>`;
  } else if (mode === "HEAT" || mode === "COOL") {
    const curTarget = mode === "HEAT" ? heatVal : coolVal;
    targetControlHtml = `
      <div class="nest-target-row">
        <button type="button" class="nest-step-btn" data-nest-delta="${-step}" title="Decrease target">−</button>
        <div class="nest-target-center">
          <span class="nest-target-label">Target ${mode === "HEAT" ? "Heat" : "Cool"}</span>
          <span class="nest-target-val">${fmtSet(curTarget)}${unitLabel}</span>
        </div>
        <button type="button" class="nest-step-btn" data-nest-delta="${step}" title="Increase target">+</button>
      </div>`;
  } else if (mode === "HEATCOOL") {
    targetControlHtml = `
      <div class="nest-range-grid">
        <div class="nest-target-row compact">
          <button type="button" class="nest-step-btn sm" data-nest-range="heat" data-nest-delta="${-step}">−</button>
          <div class="nest-target-center">
            <span class="nest-target-label">Heat</span>
            <span class="nest-target-val sm">${fmtSet(heatVal)}°</span>
          </div>
          <button type="button" class="nest-step-btn sm" data-nest-range="heat" data-nest-delta="${step}">+</button>
        </div>
        <div class="nest-target-row compact">
          <button type="button" class="nest-step-btn sm" data-nest-range="cool" data-nest-delta="${-step}">−</button>
          <div class="nest-target-center">
            <span class="nest-target-label">Cool</span>
            <span class="nest-target-val sm">${fmtSet(coolVal)}°</span>
          </div>
          <button type="button" class="nest-step-btn sm" data-nest-range="cool" data-nest-delta="${step}">+</button>
        </div>
      </div>`;
  } else {
    targetControlHtml = `<div class="muted-small" style="text-align:center;">Thermostat is turned off. Tap a mode below to resume.</div>`;
  }

  const modeButtons = [
    { id: "HEAT", label: "Heat" },
    { id: "COOL", label: "Cool" },
    { id: "HEATCOOL", label: "Auto" },
    { id: "ECO", label: "Eco" },
    { id: "OFF", label: "Off" },
  ].filter((m) => m.id === "ECO" || m.id === "OFF" || (active.available_modes || []).includes(m.id));

  bodyEl.innerHTML = `
    <div class="nest-wrap tone-${stateTone}">
      ${tabsHtml}
      <div class="nest-hero">
        <div>
          <div class="nest-room">${esc(active.name)}</div>
          <div class="nest-ambient">${esc(ambientStr)}</div>
        </div>
        <div class="nest-meta-col">
          <span class="nest-status-pill tone-${stateTone}">${esc(statusBadge)}</span>
          ${active.humidity != null ? `<span class="metric-pill">💧 ${active.humidity}% RH</span>` : ""}
        </div>
      </div>
      ${targetControlHtml}
      <div class="nest-modes-row">
        ${modeButtons
          .map((m) => {
            const isSel = (m.id === "ECO" && isEco) || (!isEco && m.id === mode);
            return `<button type="button" class="nest-mode-btn ${isSel ? "active" : ""}" data-nest-mode="${m.id}">${m.label}</button>`;
          })
          .join("")}
      </div>
    </div>
  `;

  bodyEl.querySelectorAll("[data-select-nest]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.ui.selectedNestId = btn.dataset.selectNest;
      renderThermostat(bodyEl, actionsEl, state, handlers);
    });
  });

  bodyEl.querySelectorAll("[data-nest-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      handlers.setNestMode(active.id, btn.dataset.nestMode);
    });
  });

  bodyEl.querySelectorAll("[data-nest-delta]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const delta = Number(btn.dataset.nestDelta);
      const rangeSide = btn.dataset.nestRange || null;
      handlers.nudgeNestTemp(active, delta, rangeSide, isC ? "C" : "F");
    });
  });
}

// --- 11. Live SimpliSafe Security & Sensors ---

export function renderSecurity(bodyEl, actionsEl, state, handlers) {
  setHeaderTools(actionsEl, [
    { label: "↻", title: "Refresh SimpliSafe", onClick: () => handlers.refreshSimpliSafe(true) },
  ]);

  const data = state.simplisafe;
  if (!data) {
    bodyEl.innerHTML = `<div class="muted-small" style="padding-top:8px;">Checking SimpliSafe…</div>`;
    return;
  }

  if (!data.authorized) {
    const authUrl = state.ui.ssAuthUrl || "";
    bodyEl.innerHTML = `
      <div class="ss-setup-box">
        <div class="nest-setup-icon">🛡️</div>
        <strong>Connect SimpliSafe</strong>
        ${data.error ? `<div class="muted-small" style="color:#fca5a5;">${esc(data.error)}</div>` : ""}
        <p class="muted-small">
          1. Click below to sign into SimpliSafe in a new tab.<br/>
          2. After login, copy the <code>com.simplisafe.mobile://...code=...</code> link (or just the <code>code</code> value) and paste it here.
        </p>
        <div class="inline-row" style="justify-content:center;">
          <button type="button" class="btn btn-accent btn-sm" id="ssStartAuthBtn">Open SimpliSafe Login</button>
          ${authUrl ? `<a class="btn btn-ghost btn-sm" href="${esc(authUrl)}" target="_blank" rel="noopener">Re-open Tab</a>` : ""}
        </div>
        <form class="ss-code-form" id="ssCodeForm">
          <input id="ssCodeInput" type="text" placeholder="Paste callback URL or code…" required />
          <button type="submit" class="btn btn-surface btn-sm">Connect</button>
        </form>
      </div>
    `;

    bodyEl.querySelector("#ssStartAuthBtn")?.addEventListener("click", () => handlers.startSimpliSafeAuth());
    bodyEl.querySelector("#ssCodeForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const val = bodyEl.querySelector("#ssCodeInput").value.trim();
      if (!val) return;
      await handlers.completeSimpliSafeAuth(val);
    });
    return;
  }

  const systems = data.systems || [];
  if (systems.length === 0) {
    bodyEl.innerHTML = `
      <div class="ss-setup-box">
        <div class="muted-small">${esc(data.error || "Connected, but no SimpliSafe systems found.")}</div>
        <button type="button" class="btn btn-surface btn-sm" id="ssRetryBtn">Retry</button>
      </div>
    `;
    bodyEl.querySelector("#ssRetryBtn")?.addEventListener("click", () => handlers.refreshSimpliSafe(true));
    return;
  }

  const sys = systems[0];
  const st = (sys.state || "OFF").toUpperCase();
  let stateBadge = st.replace(/_/g, " ");
  let stateCls = "ss-state-off";
  if (sys.alarm_going_off) {
    stateBadge = "🚨 ALARM!";
    stateCls = "ss-state-alarm";
  } else if (st === "HOME") {
    stateBadge = "🛡️ Armed Home";
    stateCls = "ss-state-home";
  } else if (st === "AWAY") {
    stateBadge = "🔒 Armed Away";
    stateCls = "ss-state-away";
  } else if (st === "OFF") {
    stateBadge = "Disarmed (Off)";
    stateCls = "ss-state-off";
  }

  const filter = state.ui.ssFilter || "all";
  const allDevices = sys.devices || [];
  const counts = sys.counts || {};

  const filtered = allDevices.filter((d) => {
    if (filter === "alerts") return d.severity !== "green";
    if (filter === "doors") return d.category === "doors" || d.category === "locks";
    if (filter === "cameras") return d.category === "cameras";
    if (filter === "sensors") return d.category === "sensors" || d.category === "safety";
    return true;
  });

  const filterPills = [
    { id: "all", label: `All (${allDevices.length})` },
    ...(counts.alerts > 0 ? [{ id: "alerts", label: `Alerts (${counts.alerts})` }] : []),
    { id: "doors", label: "Doors & Locks" },
    { id: "sensors", label: "Sensors" },
    { id: "cameras", label: "Cameras" },
  ];

  const devHtml =
    filtered.length === 0
      ? `<div class="muted-small" style="padding:8px 2px;">All clear in this category.</div>`
      : filtered
          .map(
            (d) => `
          <div class="ss-device-row sev-${esc(d.severity)}">
            <div class="ss-dev-left">
              <span class="sys-dot dot-${esc(d.severity)}"></span>
              <span class="ss-dev-icon">${esc(d.icon)}</span>
              <span class="ss-dev-name" title="${esc(d.name)}">${esc(d.name)}</span>
            </div>
            <div class="ss-dev-right">
              ${d.low_battery ? `<span class="ss-bat-tag" title="Low battery">🔋</span>` : ""}
              <span class="ss-dev-status sev-${esc(d.severity)}">${esc(d.status)}</span>
            </div>
          </div>`
          )
          .join("");

  const summaryBits = [];
  if (sys.power_outage) summaryBits.push("⚡ On Backup Battery");
  if (sys.offline) summaryBits.push("⚠️ Base Offline");
  if (counts.open_doors > 0) summaryBits.push(`${counts.open_doors} Open`);
  if (counts.low_battery > 0) summaryBits.push(`${counts.low_battery} Low Battery`);
  if (summaryBits.length === 0) summaryBits.push(`All ${counts.total || 0} devices normal`);

  bodyEl.innerHTML = `
    <div class="ss-wrap">
      <div class="ss-header-bar">
        <span class="ss-state-pill ${stateCls}">${esc(stateBadge)}</span>
        <span class="ss-summary-text">${esc(summaryBits.join(" • "))}</span>
      </div>
      <div class="ss-filters">
        ${filterPills
          .map(
            (f) =>
              `<button type="button" class="ss-filter-btn ${filter === f.id ? "active" : ""}" data-ss-filter="${f.id}">${esc(f.label)}</button>`
          )
          .join("")}
      </div>
      <div class="ss-devices-list">${devHtml}</div>
    </div>
  `;

  bodyEl.querySelectorAll("[data-ss-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.ui.ssFilter = btn.dataset.ssFilter;
      renderSecurity(bodyEl, actionsEl, state, handlers);
    });
  });
}

// --- Phase 2 Integration Previews ---

export function renderPreviewWidget(type, bodyEl) {
  if (type === "calendar") {
    bodyEl.innerHTML = `
      <div class="preview-wrap">
        <div class="preview-list">
          <div class="preview-row">
            <div><strong>Soccer Practice</strong><div class="preview-sub">Today • 4:30 PM</div></div>
            <span class="phase-badge">Family</span>
          </div>
          <div class="preview-row">
            <div><strong>Dentist Appointment</strong><div class="preview-sub">Tomorrow • 10:00 AM</div></div>
            <span class="phase-badge">iCloud</span>
          </div>
          <div class="preview-row">
            <div><strong>Dominican Republic Trip</strong><div class="preview-sub">Auto-feeds Countdowns</div></div>
            <span class="phase-badge">Trip</span>
          </div>
        </div>
        <div class="preview-foot">Ready for Apple iCloud Calendar (.ics / CalDAV) integration in Phase 2.</div>
      </div>
    `;
    return;
  }

  if (type === "photos") {
    bodyEl.innerHTML = `
      <div class="preview-wrap">
        <div class="photo-frame-preview">
          <div style="font-size:32px;">🖼️</div>
          <strong>Apple Shared Photo Album</strong>
          <span class="preview-sub">Local Pi-cached slideshow with smooth crossfade</span>
        </div>
        <div class="preview-foot">Ready to connect an iCloud Shared Album URL in Phase 2.</div>
      </div>
    `;
    return;
  }

  if (type === "thermostat") {
    bodyEl.innerHTML = `
      <div class="preview-wrap">
        <div class="thermostat-dial">
          <div>
            <div class="preview-sub">Indoor • Heating</div>
            <div class="thermo-temp">70°</div>
          </div>
          <div style="display:flex;gap:6px;">
            <button class="icon-btn" type="button" disabled>−</button>
            <button class="icon-btn" type="button" disabled>+</button>
          </div>
        </div>
        <div class="preview-row"><span>Target</span><strong>71°F • Heat</strong></div>
        <div class="preview-foot">Ready for Google Nest SDM API setup in Phase 2.</div>
      </div>
    `;
    return;
  }

  if (type === "music") {
    bodyEl.innerHTML = `
      <div class="preview-wrap">
        <div class="preview-row">
          <div style="display:flex;align-items:center;gap:10px;">
            <span style="font-size:26px;">🎵</span>
            <div>
              <strong>Kitchen Speaker</strong>
              <div class="preview-sub">Live artist, song &amp; cover art via LAN Cast</div>
            </div>
          </div>
        </div>
        <div class="preview-foot">Ready for local Google Home discovery (pychromecast) in Phase 2.</div>
      </div>
    `;
    return;
  }

  if (type === "security") {
    bodyEl.innerHTML = `
      <div class="preview-wrap">
        <div class="preview-row">
          <span><strong>SimpliSafe Alarm</strong></span>
          <span class="metric-pill aqi-green">Home • All Closed</span>
        </div>
        <div class="sys-dots-grid">
          <span class="sys-pill"><span class="sys-dot dot-green"></span>Front Door</span>
          <span class="sys-pill"><span class="sys-dot dot-green"></span>Garage</span>
          <span class="sys-pill"><span class="sys-dot dot-green"></span>Back Patio</span>
        </div>
        <div class="preview-foot">Ready for SimpliSafe sensor status integration in Phase 2.</div>
      </div>
    `;
    return;
  }

  if (type === "lights") {
    bodyEl.innerHTML = `
      <div class="preview-wrap">
        <div class="lights-grid">
          <div class="light-tile on"><span>Kitchen</span><span class="preview-sub">On • 80%</span></div>
          <div class="light-tile"><span>Living Room</span><span class="preview-sub">Off</span></div>
          <div class="light-tile"><span>Porch</span><span class="preview-sub">Off</span></div>
          <div class="light-tile on"><span>Dining</span><span class="preview-sub">On • 60%</span></div>
        </div>
        <div class="preview-foot">Ready to connect smart light controls in Phase 2.</div>
      </div>
    `;
  }
}
