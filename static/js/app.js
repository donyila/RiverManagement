/* رفتارهای رابط کاربری سامانه حریم‌بانی: منو، تقویم شمسی، فایل‌ها و بارگذاری */
(function () {
  "use strict";

  const FA_DIGITS = ["۰", "۱", "۲", "۳", "۴", "۵", "۶", "۷", "۸", "۹"];
  const MONTHS = [
    "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
  ];
  const DOW = ["ش", "ی", "د", "س", "چ", "پ", "ج"];

  function toFa(value) {
    return String(value).replace(/\d/g, (d) => FA_DIGITS[Number(d)]);
  }
  function toEn(value) {
    return String(value)
      .replace(/[۰-۹]/g, (d) => String(d.charCodeAt(0) - 1776))
      .replace(/[٠-٩]/g, (d) => String(d.charCodeAt(0) - 1632));
  }

  /* ------------------------------------------------------------ منوی موبایل */
  function initSidebar() {
    const toggle = document.querySelector("[data-sidebar-toggle]");
    const sidebar = document.querySelector(".sidebar");
    if (!toggle || !sidebar) return;
    let backdrop = null;

    const close = () => {
      sidebar.classList.remove("open");
      if (backdrop) {
        backdrop.remove();
        backdrop = null;
      }
    };

    toggle.addEventListener("click", () => {
      if (sidebar.classList.contains("open")) {
        close();
        return;
      }
      sidebar.classList.add("open");
      backdrop = document.createElement("div");
      backdrop.className = "sidebar-backdrop";
      backdrop.addEventListener("click", close);
      document.body.appendChild(backdrop);
    });
  }

  /* ------------------------------------------------------------ پیام‌های سیستم */
  function initMessages() {
    document.querySelectorAll(".messages-wrap .alert").forEach((alertEl) => {
      const closeBtn = alertEl.querySelector(".btn-close");
      if (closeBtn) closeBtn.addEventListener("click", () => alertEl.remove());
      setTimeout(() => {
        alertEl.style.transition = "opacity .4s ease";
        alertEl.style.opacity = "0";
        setTimeout(() => alertEl.remove(), 420);
      }, 8000);
    });
  }

  /* ----------------------------------------------------------- تقویم شمسی */
  function jParts(date) {
    try {
      const formatter = new Intl.DateTimeFormat("en-US-u-ca-persian", {
        year: "numeric", month: "numeric", day: "numeric",
      });
      const parts = formatter.formatToParts(date);
      const pick = (type) => {
        const found = parts.find((part) => part.type === type);
        return found ? parseInt(toEn(found.value), 10) : NaN;
      };
      return { jy: pick("year"), jm: pick("month"), jd: pick("day") };
    } catch (error) {
      return null;
    }
  }

  function jalaliSupported() {
    return jParts(new Date()) !== null;
  }

  const monthStartCache = new Map();

  function jalaliMonthStart(jy, jm) {
    const key = jy + "-" + jm;
    if (monthStartCache.has(key)) return new Date(monthStartCache.get(key));
    let cursor = new Date(jy + 621, 2, 1);
    for (let i = 0; i < 420; i += 1) {
      const p = jParts(cursor);
      if (p && p.jy === jy && p.jm === jm && p.jd === 1) {
        monthStartCache.set(key, cursor.getTime());
        return new Date(cursor);
      }
      cursor = new Date(cursor.getTime() + 86400000);
    }
    return null;
  }

  function formatValue(jy, jm, jd) {
    const pad = (n) => String(n).padStart(2, "0");
    return jy + "/" + pad(jm) + "/" + pad(jd);
  }

  function parseInputValue(value) {
    const text = toEn(value || "").replace(/[-.]/g, "/").replace(/\s/g, "");
    const match = text.match(/^(\d{4})\/(\d{1,2})\/(\d{1,2})$/);
    if (!match) return null;
    return { jy: +match[1], jm: +match[2], jd: +match[3] };
  }

  function buildDatePicker(input) {
    if (!jalaliSupported()) return;

    let popup = null;
    let view = null;

    const todayParts = () => jParts(new Date());

    function render() {
      if (!popup || !view) return;
      const first = jalaliMonthStart(view.jy, view.jm);
      popup.innerHTML = "";
      if (!first) return;

      const header = document.createElement("div");
      header.className = "jdp-header";

      const prevYear = document.createElement("button");
      prevYear.type = "button";
      prevYear.textContent = "»";
      prevYear.title = "سال قبل";
      prevYear.addEventListener("click", () => { view.jy -= 1; render(); });

      const prevMonth = document.createElement("button");
      prevMonth.type = "button";
      prevMonth.textContent = "›";
      prevMonth.title = "ماه قبل";
      prevMonth.addEventListener("click", () => {
        view.jm -= 1;
        if (view.jm < 1) { view.jm = 12; view.jy -= 1; }
        render();
      });

      const title = document.createElement("div");
      title.className = "jdp-title";
      title.textContent = MONTHS[view.jm - 1] + " " + toFa(view.jy);

      const nextMonth = document.createElement("button");
      nextMonth.type = "button";
      nextMonth.textContent = "‹";
      nextMonth.title = "ماه بعد";
      nextMonth.addEventListener("click", () => {
        view.jm += 1;
        if (view.jm > 12) { view.jm = 1; view.jy += 1; }
        render();
      });

      const nextYear = document.createElement("button");
      nextYear.type = "button";
      nextYear.textContent = "«";
      nextYear.title = "سال بعد";
      nextYear.addEventListener("click", () => { view.jy += 1; render(); });

      header.append(prevYear, prevMonth, title, nextMonth, nextYear);
      popup.appendChild(header);

      const grid = document.createElement("div");
      grid.className = "jdp-grid";
      DOW.forEach((label) => {
        const cell = document.createElement("div");
        cell.className = "dow";
        cell.textContent = label;
        grid.appendChild(cell);
      });

      const offset = (first.getDay() + 1) % 7;
      const startDate = new Date(first.getTime() - offset * 86400000);
      const selected = parseInputValue(input.value);
      const today = todayParts();

      for (let i = 0; i < 42; i += 1) {
        const day = new Date(startDate.getTime() + i * 86400000);
        const p = jParts(day);
        (function (parts, dateObj) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.textContent = toFa(parts.jd);
          if (parts.jm !== view.jm) btn.classList.add("muted");
          if (today && parts.jy === today.jy && parts.jm === today.jm && parts.jd === today.jd) {
            btn.classList.add("today");
          }
          if (selected && parts.jy === selected.jy && parts.jm === selected.jm && parts.jd === selected.jd) {
            btn.classList.add("selected");
          }
          btn.addEventListener("click", () => {
            input.value = formatValue(parts.jy, parts.jm, parts.jd);
            input.dispatchEvent(new Event("change", { bubbles: true }));
            close();
          });
          btn.dataset.date = dateObj.toISOString();
          grid.appendChild(btn);
        })(p, day);
      }
      popup.appendChild(grid);

      const footer = document.createElement("div");
      footer.className = "jdp-footer";
      const todayBtn = document.createElement("button");
      todayBtn.type = "button";
      todayBtn.textContent = "امروز";
      todayBtn.addEventListener("click", () => {
        const p = todayParts();
        if (p) {
          input.value = formatValue(p.jy, p.jm, p.jd);
          input.dispatchEvent(new Event("change", { bubbles: true }));
        }
        close();
      });
      const clearBtn = document.createElement("button");
      clearBtn.type = "button";
      clearBtn.textContent = "پاک کردن";
      clearBtn.addEventListener("click", () => {
        input.value = "";
        input.dispatchEvent(new Event("change", { bubbles: true }));
        close();
      });
      footer.append(todayBtn, clearBtn);
      popup.appendChild(footer);

      const container = input.closest(".date-field") || input.parentElement;
      if (container && popup.parentElement !== container) {
        container.style.position = container.style.position || "relative";
        container.appendChild(popup);
      }
    }

    function open() {
      if (!popup) {
        popup = document.createElement("div");
        popup.className = "jdp-popup";
        document.body.addEventListener("click", onDocumentClick, true);
      }
      const parsed = parseInputValue(input.value);
      const p = parsed || todayParts();
      view = { jy: p.jy, jm: p.jm };
      render();
      popup.style.display = "block";
    }

    function close() {
      if (popup) popup.style.display = "none";
    }

    function onDocumentClick(event) {
      if (!popup) return;
      if (popup.contains(event.target) || event.target === input) return;
      close();
    }

    input.addEventListener("focus", open);
    input.addEventListener("click", open);
    input.addEventListener("input", () => {
      if (input.value.length >= 8) close();
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "Escape") close();
    });
  }

  function initDatePickers() {
    document.querySelectorAll('input[data-jalali="1"]').forEach(buildDatePicker);
  }

  /* --------------------------------------------------- فهرست‌های «سایر» */
  function initOtherFields() {
    document.querySelectorAll("[data-other-input]").forEach((otherInput) => {
      const select = document.querySelector('select[name="' + otherInput.dataset.otherInput + '"]');
      if (!select) return;
      const wrapper = otherInput.closest(".other-field") || otherInput.parentElement;
      const sync = () => {
        const isOther = select.value === "__other__";
        wrapper.classList.toggle("visible", isOther);
        otherInput.required = isOther;
        if (!isOther) otherInput.value = "";
      };
      select.addEventListener("change", sync);
      sync();
    });
  }

  /* ------------------------------------------- انتخاب شخص از فهرست مرکزی */
  function initPersonSelects() {
    document.querySelectorAll("select[data-person-select]").forEach((select) => {
      const targetName = select.dataset.personTarget;
      const target = targetName ? document.querySelector('[name="' + targetName + '"]') : null;
      if (!target) return;
      const sync = () => {
        const option = select.options[select.selectedIndex];
        if (select.value && option) {
          target.value = option.textContent.trim();
          target.dispatchEvent(new Event("input", { bubbles: true }));
        }
      };
      select.addEventListener("change", sync);
      sync();
    });
  }

  /* ------------------------------- نمایش شرح «سایر» در وضعیت‌های قضایی */
  function initStatusOtherFields() {
    document.querySelectorAll("[data-status-other]").forEach((wrapper) => {
      const form = wrapper.closest("form");
      if (!form) return;
      const boxes = form.querySelectorAll('input[name="statuses"]');
      if (!boxes.length) return;
      const input = wrapper.querySelector("input, textarea");
      const sync = () => {
        const isOther = Array.prototype.some.call(
          boxes,
          (box) => box.checked && box.value === "سایر"
        );
        wrapper.classList.toggle("visible", isOther);
        if (input) {
          input.required = isOther;
          if (!isOther) input.value = "";
        }
      };
      boxes.forEach((box) => box.addEventListener("change", sync));
      sync();
    });
  }

  /* ------------------------------------------ اعتبارسنجی عددی سمت کاربر */
  const NUMERIC_PATTERNS = {
    integer: /^[0-9۰-۹٠-٩]+$/,
    decimal: /^[0-9۰-۹٠-٩]+([.٫][0-9۰-۹٠-٩]+)?$/,
  };

  function numericValid(input) {
    const value = (input.value || "").trim();
    if (!value) return true;
    const pattern = NUMERIC_PATTERNS[input.dataset.numeric] || NUMERIC_PATTERNS.decimal;
    return pattern.test(value);
  }

  function initNumericInputs() {
    document.querySelectorAll('input[data-numeric]').forEach((input) => {
      let hint = input.parentElement.querySelector('.js-numeric-error');
      if (!hint) {
        hint = document.createElement('div');
        hint.className = 'invalid-feedback js-numeric-error';
        hint.textContent =
          input.dataset.numeric === 'integer' ? 'این فیلد فقط عدد صحیح می‌پذیرد.' : 'این فیلد فقط عدد (با امکان اعشار) می‌پذیرد.';
        input.parentElement.appendChild(hint);
      }
      const validate = () => {
        const ok = numericValid(input);
        input.classList.toggle('is-invalid', !ok);
        hint.style.display = ok ? 'none' : 'block';
        return ok;
      };
      input.addEventListener('input', validate);
      input.addEventListener('blur', validate);
      if (input.form) {
        input.form.addEventListener('submit', (event) => {
          if (!validate()) {
            event.preventDefault();
            event.stopImmediatePropagation();
            input.focus();
          }
        });
      }
    });
  }

  /* ------------------------------------------------------------ فایل‌ها */
  function initFileInputs() {
    document.querySelectorAll('input[type="file"]').forEach((input) => {
      const hint = document.querySelector('[data-file-hint="' + input.id + '"]');
      if (!hint) return;
      input.addEventListener("change", () => {
        const files = Array.from(input.files || []);
        if (!files.length) {
          hint.textContent = "";
          return;
        }
        const names = files.map((file) => file.name).join("، ");
        hint.textContent = files.length + " فایل انتخاب شد: " + names;
      });
    });
  }

  /* ------------------------------------------------- وضعیت بارگذاری فرم */
  function initFormLoading() {
    const overlay = document.createElement("div");
    overlay.className = "form-loading-overlay";
    overlay.innerHTML =
      '<div class="box"><div class="spinner-border spinner-border-sm text-primary mb-2" role="status"></div>' +
      "<div>در حال ارسال اطلاعات، لطفاً صبر کنید…</div></div>";
    document.body.appendChild(overlay);

    document.querySelectorAll("form[data-loading='true']").forEach((form) => {
      form.addEventListener("submit", () => {
        if (!form.checkValidity()) return;
        overlay.classList.add("active");
        form.querySelectorAll('button[type="submit"]').forEach((btn) => {
          btn.disabled = true;
          if (!btn.dataset.originalText) btn.dataset.originalText = btn.innerHTML;
          btn.innerHTML =
            '<span class="spinner-border spinner-border-sm me-1" role="status"></span> در حال انجام…';
        });
      });
    });

    window.addEventListener("pageshow", () => overlay.classList.remove("active"));
  }

  /* ------------------------------------------------------- نمودارها (رنگ‌ها) */
  window.HRCharts = {
    palette: ["#1f4e5a", "#2f7d8c", "#73a9b3", "#b8860b", "#7c9c85", "#a86b5c"],
    baseOptions: function () {
      return {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            position: "bottom",
            labels: {
              font: { family: "Vazirmatn", size: 12 },
              boxWidth: 12,
              padding: 14,
            },
          },
          tooltip: {
            titleFont: { family: "Vazirmatn" },
            bodyFont: { family: "Vazirmatn" },
          },
        },
        scales: {
          x: {
            ticks: { font: { family: "Vazirmatn", size: 11 } },
            grid: { display: false },
          },
          y: {
            beginAtZero: true,
            ticks: {
              precision: 0,
              font: { family: "Vazirmatn", size: 11 },
              callback: function (value) { return toFa(value); },
            },
          },
        },
      };
    },
    faLabels: function (values) {
      return values.map(function (value) { return toFa(value); });
    },
  };

  document.addEventListener("DOMContentLoaded", function () {
    initSidebar();
    initMessages();
    initDatePickers();
    initOtherFields();
    initPersonSelects();
    initStatusOtherFields();
    initNumericInputs();
    initFileInputs();
    initFormLoading();
  });
})();
