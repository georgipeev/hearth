/**
 * Per-device On-Screen Touch Keyboard for Hearth (Raspberry Pi kiosk mode).
 *
 * Activates ONLY when:
 *   - URL has `?osk=1` (e.g. Pi kiosk startup URL), OR
 *   - `localStorage.getItem("hearth_osk") === "1"` (per-browser Settings toggle)
 * Never activates automatically on laptops or iOS/Android devices.
 */

const STORAGE_KEY = "hearth_osk";
const TEXT_INPUT_TYPES = new Set(["text", "password", "search", "email", "url", "tel", "number", ""]);

const ROWS_EN = [
  ["q", "w", "e", "r", "t", "y", "u", "i", "o", "p"],
  ["a", "s", "d", "f", "g", "h", "j", "k", "l"],
  ["SHIFT", "z", "x", "c", "v", "b", "n", "m", "BACKSPACE"],
  ["MODE", "LANG", ",", "SPACE", ".", "ENTER", "HIDE"],
];

// Standard Bulgarian Traditional Phonetic (all 30 Cyrillic letters)
const ROWS_BG = [
  ["я", "в", "е", "р", "т", "ъ", "у", "и", "о", "п", "ш", "щ"],
  ["а", "с", "д", "ф", "г", "х", "й", "к", "л", "ю"],
  ["SHIFT", "з", "ь", "ц", "ж", "б", "н", "м", "ч", "BACKSPACE"],
  ["MODE", "LANG", ",", "SPACE", ".", "ENTER", "HIDE"],
];

const ROWS_SYM = [
  ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
  ["-", "/", ":", ";", "(", ")", "$", "&", "@", '"'],
  ["#", "%", "_", "+", "=", "?", "!", "'", "BACKSPACE"],
  ["MODE", "LANG", ",", "SPACE", ".", "ENTER", "HIDE"],
];

export function isOskEnabled() {
  const params = new URLSearchParams(window.location.search);
  const q = params.get("osk");
  if (q === "1" || q === "true") return true;
  if (q === "0" || q === "false") return false;
  try {
    return window.localStorage.getItem(STORAGE_KEY) === "1";
  } catch (_) {
    return false;
  }
}

export function setOskPreference(enabled) {
  try {
    window.localStorage.setItem(STORAGE_KEY, enabled ? "1" : "0");
  } catch (_) {
    // ignore
  }
  window.dispatchEvent(new CustomEvent("hearth-osk-change", { detail: { enabled: Boolean(enabled) } }));
}

function isTextTarget(el) {
  if (!el || el.disabled || el.readOnly) return false;
  if (el.tagName === "TEXTAREA") return true;
  if (el.tagName === "INPUT") {
    const t = (el.type || "text").toLowerCase();
    return TEXT_INPUT_TYPES.has(t);
  }
  return false;
}

class HearthKeyboard {
  constructor() {
    this.activeEl = null;
    this.visible = false;
    this.mode = "alpha"; // "alpha" | "sym"
    this.lang = "en"; // "en" | "bg"
    this.shift = 0; // 0 = off, 1 = once, 2 = caps lock
    this.lastShiftTap = 0;

    this.root = null;
    this.rowsEl = null;
    this._ensureDOM();
    this._bindGlobalEvents();
  }

  _ensureDOM() {
    if (document.getElementById("hearthOskDock")) {
      this.root = document.getElementById("hearthOskDock");
      return;
    }

    const dock = document.createElement("div");
    dock.id = "hearthOskDock";
    dock.className = "osk-dock";
    dock.setAttribute("role", "dialog");
    dock.setAttribute("aria-label", "On-screen keyboard");
    dock.hidden = true;

    dock.innerHTML = `<div class="osk-rows" id="oskRows"></div>`;

    // Prevent tapping anywhere on the keyboard from blurring the active input
    dock.addEventListener("pointerdown", (e) => {
      e.preventDefault();
    });

    document.body.appendChild(dock);
    this.root = dock;
    this.rowsEl = dock.querySelector("#oskRows");

    this._renderKeys();
  }

  _bindGlobalEvents() {
    document.addEventListener("focusin", (e) => {
      if (!isOskEnabled()) return;
      const target = e.target;
      if (!isTextTarget(target)) return;
      target.setAttribute("inputmode", "none");
      this.showFor(target);
    });

    document.addEventListener("pointerdown", (e) => {
      if (!this.visible) return;
      if (this.root.contains(e.target)) return;
      if (isTextTarget(e.target)) return;
      this.hide(false);
    });

    window.addEventListener("hearth-osk-change", (e) => {
      if (!e.detail?.enabled && this.visible) {
        this.hide(false);
      }
    });
  }

  showFor(el) {
    this.activeEl = el;
    this.visible = true;
    this.mode = "alpha";
    this.shift = 0;
    if ((el.type || "").toLowerCase() === "password") {
      this.lang = "en";
    }
    this.root.hidden = false;
    document.body.classList.add("osk-open");
    this._renderKeys();
    setTimeout(() => {
      try {
        el.scrollIntoView({ block: "center", behavior: "smooth" });
      } catch (_) {
        // ignore
      }
    }, 60);
  }

  hide(blurInput) {
    this.visible = false;
    this.root.hidden = true;
    document.body.classList.remove("osk-open");
    if (blurInput && this.activeEl) {
      try {
        this.activeEl.blur();
      } catch (_) {
        // ignore
      }
    }
    this.activeEl = null;
  }

  _renderKeys() {
    const layout =
      this.mode === "sym"
        ? ROWS_SYM
        : this.lang === "bg"
          ? ROWS_BG
          : ROWS_EN;
    this.rowsEl.innerHTML = "";
    this.root.dataset.lang = this.lang;

    for (const row of layout) {
      const rowDiv = document.createElement("div");
      rowDiv.className = "osk-row";

      for (const token of row) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "osk-key";

        if (token === "SHIFT") {
          btn.classList.add("osk-key-wide", "osk-key-fn");
          if (this.shift > 0) btn.classList.add("is-active");
          btn.textContent = this.shift === 2 ? "⇪ CAPS" : "⇧";
          btn.dataset.key = "SHIFT";
        } else if (token === "BACKSPACE") {
          btn.classList.add("osk-key-wide", "osk-key-fn");
          btn.textContent = "⌫";
          btn.dataset.key = "BACKSPACE";
        } else if (token === "MODE") {
          btn.classList.add("osk-key-wide", "osk-key-fn");
          btn.textContent = this.mode === "sym" ? (this.lang === "bg" ? "АБВ" : "ABC") : "123";
          btn.dataset.key = "MODE";
        } else if (token === "LANG") {
          btn.classList.add("osk-key-wide", "osk-key-fn", "osk-key-lang");
          btn.textContent = this.lang === "bg" ? "🌐 БГ" : "🌐 EN";
          btn.title = this.lang === "bg" ? "Switch to English" : "Превключи на Български (фонетична)";
          btn.dataset.key = "LANG";
        } else if (token === "SPACE") {
          btn.classList.add("osk-key-space");
          btn.textContent = this.lang === "bg" ? "Интервал (БГ)" : "Space";
          btn.dataset.key = "SPACE";
        } else if (token === "ENTER") {
          btn.classList.add("osk-key-wide", "osk-key-enter");
          btn.textContent = this.activeEl?.tagName === "TEXTAREA" ? "Return ↵" : "Go ↵";
          btn.dataset.key = "ENTER";
        } else if (token === "HIDE") {
          btn.classList.add("osk-key-fn");
          btn.textContent = "⌨⌄";
          btn.title = "Hide keyboard";
          btn.dataset.key = "HIDE";
        } else {
          const ch = this.mode === "alpha" && this.shift > 0 ? token.toUpperCase() : token;
          btn.textContent = ch;
          btn.dataset.key = ch;
        }

        btn.addEventListener("pointerdown", (e) => {
          e.preventDefault();
          e.stopPropagation();
          this._handleKey(btn.dataset.key);
        });

        rowDiv.appendChild(btn);
      }

      this.rowsEl.appendChild(rowDiv);
    }
  }

  _handleKey(key) {
    if (!this.activeEl) return;

    if (key === "SHIFT") {
      const now = Date.now();
      if (this.shift === 1 && now - this.lastShiftTap < 360) {
        this.shift = 2;
      } else if (this.shift > 0) {
        this.shift = 0;
      } else {
        this.shift = 1;
      }
      this.lastShiftTap = now;
      this._renderKeys();
      return;
    }

    if (key === "MODE") {
      this.mode = this.mode === "sym" ? "alpha" : "sym";
      this._renderKeys();
      return;
    }

    if (key === "LANG") {
      this.lang = this.lang === "en" ? "bg" : "en";
      this.mode = "alpha";
      this._renderKeys();
      return;
    }

    if (key === "HIDE") {
      this.hide(true);
      return;
    }

    if (key === "BACKSPACE") {
      this._deleteBackward();
      return;
    }

    if (key === "SPACE") {
      this._insertText(" ");
      return;
    }

    if (key === "ENTER") {
      if (this.activeEl.tagName === "TEXTAREA") {
        this._insertText("\n");
        return;
      }
      const form = this.activeEl.closest("form");
      const target = this.activeEl;
      if (form) {
        if (typeof form.requestSubmit === "function") {
          form.requestSubmit();
        } else {
          form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
        }
      } else {
        target.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", bubbles: true }));
      }
      this.hide(true);
      return;
    }

    this._insertText(key);
    if (this.shift === 1) {
      this.shift = 0;
      this._renderKeys();
    }
  }

  _insertText(str) {
    const el = this.activeEl;
    if (!el) return;
    const val = el.value || "";
    const maxLen = el.maxLength > 0 ? el.maxLength : Infinity;
    let start = typeof el.selectionStart === "number" ? el.selectionStart : val.length;
    let end = typeof el.selectionEnd === "number" ? el.selectionEnd : val.length;
    const nextVal = val.slice(0, start) + str + val.slice(end);
    if (nextVal.length > maxLen) return;

    el.value = nextVal;
    const caret = start + str.length;
    try {
      el.setSelectionRange(caret, caret);
    } catch (_) {
      // number/email inputs don't always support setSelectionRange
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }

  _deleteBackward() {
    const el = this.activeEl;
    if (!el) return;
    const val = el.value || "";
    if (!val) return;
    let start = typeof el.selectionStart === "number" ? el.selectionStart : val.length;
    let end = typeof el.selectionEnd === "number" ? el.selectionEnd : val.length;

    if (start === end && start > 0) {
      start -= 1;
    }
    el.value = val.slice(0, start) + val.slice(end);
    try {
      el.setSelectionRange(start, start);
    } catch (_) {
      // ignore
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }
}

let _instance = null;
export function initTouchKeyboard() {
  if (!_instance) {
    _instance = new HearthKeyboard();
  }
  return _instance;
}

// Auto-initialize when loaded directly (e.g. on the Password Unlock page)
if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => initTouchKeyboard(), { once: true });
} else {
  initTouchKeyboard();
}
