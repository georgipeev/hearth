/**
 * Touch-friendly 12-column drag & resize window grid for Hearth.
 * Uses Pointer Events (mouse + touch + pen) with zero external dependencies.
 */

const COLS = 12;
const ROWS = 12;
const GAP = 12;
const MIN_ROW_H = 54;
const MOBILE_ROW_H = 72;

function overlaps(a, b) {
  return (
    a.x < b.x + b.w &&
    a.x + a.w > b.x &&
    a.y < b.y + b.h &&
    a.y + a.h > b.y
  );
}

export class HearthGrid {
  constructor(canvasEl, { getCatalogItem, renderWidgetContent, onLayoutChange, onRemoveWidget }) {
    this.canvas = canvasEl;
    this.getCatalogItem = getCatalogItem;
    this.renderWidgetContent = renderWidgetContent;
    this.onLayoutChange = onLayoutChange;
    this.onRemoveWidget = onRemoveWidget;

    this.layout = [];
    this.editMode = false;
    this.elements = new Map(); // id -> DOM element
    this.ghostEl = null;

    this._onWindowResize = () => this.applyPositions();
    window.addEventListener("resize", this._onWindowResize);
    if (typeof ResizeObserver !== "undefined") {
      this._ro = new ResizeObserver(() => this.applyPositions());
      this._ro.observe(this.canvas);
    }
  }

  setEditMode(enabled) {
    this.editMode = Boolean(enabled);
    document.body.classList.toggle("edit-mode", this.editMode);
  }

  setLayout(layoutItems) {
    this.layout = layoutItems.map((item) => ({ ...item }));
    this.rebuildDOM();
  }

  getLayout() {
    return this.layout.map((item) => ({ ...item }));
  }

  isCompactMobile() {
    return window.innerWidth < 740;
  }

  getMetrics() {
    const width = Math.max(300, this.canvas.clientWidth);
    const colW = (width - GAP * (COLS - 1)) / COLS;

    const topbar = document.querySelector(".topbar");
    const stage = this.canvas.closest(".dashboard-stage");
    const topbarH = topbar ? topbar.getBoundingClientRect().height : 62;
    let padY = 28;
    if (stage) {
      const cs = window.getComputedStyle(stage);
      padY = (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0);
    }

    const availH = Math.max(480, Math.floor(window.innerHeight - topbarH - padY));
    const rowH = Math.max(MIN_ROW_H, (availH - GAP * (ROWS - 1)) / ROWS);
    return { width, colW, rowH, gap: GAP, availH };
  }

  gridToPx(item) {
    const { colW, rowH, gap } = this.getMetrics();
    return {
      left: item.x * (colW + gap),
      top: item.y * (rowH + gap),
      width: item.w * colW + (item.w - 1) * gap,
      height: item.h * rowH + (item.h - 1) * gap,
    };
  }

  findOpenSpot(w, h) {
    for (let y = 0; y < 40; y++) {
      for (let x = 0; x <= COLS - w; x++) {
        const candidate = { x, y, w, h };
        if (!this.layout.some((existing) => overlaps(candidate, existing))) {
          return { x, y };
        }
      }
    }
    const maxY = this.layout.reduce((acc, it) => Math.max(acc, it.y + it.h), 0);
    return { x: 0, y: maxY };
  }

  addWidget(type) {
    const meta = this.getCatalogItem(type);
    if (!meta) return null;
    const w = meta.default_w || 4;
    const h = meta.default_h || 3;
    const pos = this.findOpenSpot(w, h);
    const item = {
      id: `w-${type}-${Math.random().toString(36).slice(2, 7)}`,
      type,
      x: pos.x,
      y: pos.y,
      w,
      h,
    };
    this.layout.push(item);
    this.rebuildDOM();
    this.onLayoutChange(this.getLayout());
    return item;
  }

  removeWidget(id) {
    this.layout = this.layout.filter((it) => it.id !== id);
    this.rebuildDOM();
    this.onLayoutChange(this.getLayout());
    if (this.onRemoveWidget) this.onRemoveWidget(id);
  }

  resolveCollisions(movedId) {
    const moved = this.layout.find((it) => it.id === movedId);
    if (!moved) return;

    // Iteratively push down any overlapping widgets so nothing overlaps
    let changed = true;
    let safety = 0;
    while (changed && safety < 80) {
      changed = false;
      safety++;
      const sorted = [...this.layout].sort((a, b) => a.y - b.y || a.x - b.x);
      for (const item of sorted) {
        if (item.id === movedId) continue;
        for (const other of sorted) {
          if (other.id === item.id) continue;
          if (overlaps(item, other)) {
            if (other.id === movedId || other.y <= item.y) {
              item.y = other.y + other.h;
              changed = true;
            }
          }
        }
      }
    }
  }

  rebuildDOM() {
    this.canvas.innerHTML = "";
    this.elements.clear();

    for (const item of this.layout) {
      const meta = this.getCatalogItem(item.type) || {
        title: item.type,
        icon: "⬜",
        phase: 1,
        min_w: 2,
        min_h: 2,
      };

      const win = document.createElement("section");
      win.className = "widget-window";
      win.dataset.id = item.id;
      win.dataset.type = item.type;

      const header = document.createElement("header");
      header.className = "widget-header";

      const titleGroup = document.createElement("div");
      titleGroup.className = "widget-title-group";
      titleGroup.innerHTML = `
        <span class="widget-icon">${meta.icon}</span>
        <span class="widget-title">${meta.title}</span>
        ${meta.phase === 2 ? '<span class="phase-badge">Phase 2</span>' : ""}
      `;

      const actions = document.createElement("div");
      actions.className = "widget-header-actions";
      actions.dataset.slot = "actions";

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "widget-remove-btn";
      removeBtn.title = `Remove ${meta.title}`;
      removeBtn.textContent = "×";
      removeBtn.addEventListener("pointerdown", (e) => e.stopPropagation());
      removeBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        this.removeWidget(item.id);
      });
      actions.appendChild(removeBtn);

      header.appendChild(titleGroup);
      header.appendChild(actions);

      const body = document.createElement("div");
      body.className = "widget-body";

      const resizeHandle = document.createElement("div");
      resizeHandle.className = "resize-handle";
      resizeHandle.title = "Drag to resize";

      win.appendChild(header);
      win.appendChild(body);
      win.appendChild(resizeHandle);

      this._attachDrag(header, win, item.id);
      this._attachResize(resizeHandle, win, item.id);

      this.canvas.appendChild(win);
      this.elements.set(item.id, win);

      this.renderWidgetContent(item, body, actions);
    }

    this.applyPositions();
  }

  getBodyElement(id) {
    const win = this.elements.get(id);
    return win ? win.querySelector(".widget-body") : null;
  }

  getActionsElement(id) {
    const win = this.elements.get(id);
    return win ? win.querySelector('[data-slot="actions"]') : null;
  }

  applyPositions() {
    if (this.isCompactMobile()) {
      // Responsive stacked view on narrow phones while keeping 12-col layout intact
      let cursorY = 0;
      const width = this.canvas.clientWidth;
      const sorted = [...this.layout].sort((a, b) => a.y - b.y || a.x - b.x);
      for (const item of sorted) {
        const el = this.elements.get(item.id);
        if (!el) continue;
        const clampedH = Math.min(item.h, 6);
        const hPx = Math.max(170, clampedH * MOBILE_ROW_H + (clampedH - 1) * GAP);
        el.style.left = "0px";
        el.style.top = `${cursorY}px`;
        el.style.width = `${width}px`;
        el.style.height = `${hPx}px`;
        cursorY += hPx + GAP;
      }
      this.canvas.style.height = `${Math.max(400, cursorY)}px`;
      return;
    }

    const { colW, rowH, gap, availH } = this.getMetrics();
    this.canvas.style.setProperty("--grid-col-stride", `${colW + gap}px`);
    this.canvas.style.setProperty("--grid-row-stride", `${rowH + gap}px`);

    let maxRowBottom = ROWS;
    for (const item of this.layout) {
      const el = this.elements.get(item.id);
      if (!el) continue;
      const rect = this.gridToPx(item);
      el.style.left = `${rect.left}px`;
      el.style.top = `${rect.top}px`;
      el.style.width = `${rect.width}px`;
      el.style.height = `${rect.height}px`;
      maxRowBottom = Math.max(maxRowBottom, item.y + item.h);
    }

    const canvasH = maxRowBottom <= ROWS
      ? availH
      : Math.ceil(maxRowBottom * rowH + (maxRowBottom - 1) * gap);
    this.canvas.style.height = `${canvasH}px`;
  }

  _showGhost(item) {
    if (!this.ghostEl) {
      this.ghostEl = document.createElement("div");
      this.ghostEl.className = "grid-ghost";
      this.canvas.appendChild(this.ghostEl);
    }
    const r = this.gridToPx(item);
    this.ghostEl.style.left = `${r.left}px`;
    this.ghostEl.style.top = `${r.top}px`;
    this.ghostEl.style.width = `${r.width}px`;
    this.ghostEl.style.height = `${r.height}px`;
  }

  _hideGhost() {
    if (this.ghostEl) {
      this.ghostEl.remove();
      this.ghostEl = null;
    }
  }

  _attachDrag(handleEl, winEl, id) {
    handleEl.addEventListener("pointerdown", (e) => {
      if (!this.editMode || this.isCompactMobile()) return;
      if (e.target.closest("button")) return;
      e.preventDefault();

      const item = this.layout.find((it) => it.id === id);
      if (!item) return;

      const startRect = this.gridToPx(item);
      const startX = e.clientX;
      const startY = e.clientY;
      const { colW, rowH, gap } = this.getMetrics();

      winEl.classList.add("is-dragging");
      handleEl.setPointerCapture(e.pointerId);
      this._showGhost(item);

      const onMove = (ev) => {
        const dx = ev.clientX - startX;
        const dy = ev.clientY - startY;
        const rawLeft = Math.max(0, startRect.left + dx);
        const rawTop = Math.max(0, startRect.top + dy);

        winEl.style.left = `${rawLeft}px`;
        winEl.style.top = `${rawTop}px`;

        const snapX = Math.max(
          0,
          Math.min(COLS - item.w, Math.round(rawLeft / (colW + gap)))
        );
        const snapY = Math.max(0, Math.min(36, Math.round(rawTop / (rowH + gap))));

        if (snapX !== item.x || snapY !== item.y) {
          item.x = snapX;
          item.y = snapY;
          this._showGhost(item);
        }
      };

      const onUp = () => {
        winEl.classList.remove("is-dragging");
        handleEl.removeEventListener("pointermove", onMove);
        handleEl.removeEventListener("pointerup", onUp);
        handleEl.removeEventListener("pointercancel", onUp);
        this._hideGhost();
        this.resolveCollisions(id);
        this.applyPositions();
        this.onLayoutChange(this.getLayout());
      };

      handleEl.addEventListener("pointermove", onMove);
      handleEl.addEventListener("pointerup", onUp);
      handleEl.addEventListener("pointercancel", onUp);
    });
  }

  _attachResize(handleEl, winEl, id) {
    handleEl.addEventListener("pointerdown", (e) => {
      if (!this.editMode || this.isCompactMobile()) return;
      e.preventDefault();
      e.stopPropagation();

      const item = this.layout.find((it) => it.id === id);
      if (!item) return;
      const meta = this.getCatalogItem(item.type) || { min_w: 2, min_h: 2 };

      const startRect = this.gridToPx(item);
      const startX = e.clientX;
      const startY = e.clientY;
      const { colW, rowH, gap } = this.getMetrics();

      winEl.classList.add("is-resizing");
      handleEl.setPointerCapture(e.pointerId);
      this._showGhost(item);

      const onMove = (ev) => {
        const dx = ev.clientX - startX;
        const dy = ev.clientY - startY;
        const rawW = Math.max(140, startRect.width + dx);
        const rawH = Math.max(88, startRect.height + dy);

        winEl.style.width = `${rawW}px`;
        winEl.style.height = `${rawH}px`;

        const snapW = Math.max(
          meta.min_w || 2,
          Math.min(COLS - item.x, Math.round((rawW + gap) / (colW + gap)))
        );
        const snapH = Math.max(
          meta.min_h || 2,
          Math.min(ROWS, Math.round((rawH + gap) / (rowH + gap)))
        );

        if (snapW !== item.w || snapH !== item.h) {
          item.w = snapW;
          item.h = snapH;
          this._showGhost(item);
        }
      };

      const onUp = () => {
        winEl.classList.remove("is-resizing");
        handleEl.removeEventListener("pointermove", onMove);
        handleEl.removeEventListener("pointerup", onUp);
        handleEl.removeEventListener("pointercancel", onUp);
        this._hideGhost();
        this.resolveCollisions(id);
        this.applyPositions();
        this.onLayoutChange(this.getLayout());
      };

      handleEl.addEventListener("pointermove", onMove);
      handleEl.addEventListener("pointerup", onUp);
      handleEl.addEventListener("pointercancel", onUp);
    });
  }
}
