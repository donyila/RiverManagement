/* جست‌وجوی خودکار اشخاص در فیلد نام متخلف / نام متقاضی (مشترک برای همه فرم‌ها) */
(function () {
  "use strict";

  const MIN_LENGTH = 3;
  const DEBOUNCE_MS = 250;
  const FA_DIGITS = ["۰", "۱", "۲", "۳", "۴", "۵", "۶", "۷", "۸", "۹"];

  function toFa(value) {
    return String(value == null ? "" : value).replace(/\d/g, (d) => FA_DIGITS[Number(d)]);
  }

  function normalizeText(value) {
    return String(value || "")
      .replace(/[يىئ]/g, "ی")
      .replace(/ك/g, "ک")
      .replace(/[\u200c\u200d]/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .toLowerCase();
  }

  function setupAutocomplete(input) {
    const form = input.closest("form");
    if (!form) return;
    const hiddenId = input.dataset.personHidden || "id_person";
    const createId = input.dataset.personCreateInput || "id_person_create";
    const selectedId = input.dataset.personSelectedInput || "id_person_selected";
    const hidden = form.querySelector("#" + hiddenId) || form.querySelector('input[name="person"]');
    const createInput = form.querySelector("#" + createId);
    const selectedInput = form.querySelector("#" + selectedId);
    if (!hidden) return;
    const searchUrl = input.dataset.personSearchUrl;

    const wrapper = document.createElement("div");
    wrapper.className = "person-autocomplete-wrap";
    input.parentNode.insertBefore(wrapper, input);
    wrapper.appendChild(input);

    const menu = document.createElement("div");
    menu.className = "person-autocomplete-menu";
    menu.id = input.id + "_menu";
    menu.setAttribute("role", "listbox");
    menu.hidden = true;
    wrapper.appendChild(menu);

    const status = document.createElement("div");
    status.className = "person-autocomplete-status help-inline";
    status.setAttribute("aria-live", "polite");
    wrapper.appendChild(status);
    input.setAttribute("aria-controls", menu.id);

    const state = {
      seq: 0,
      timer: null,
      controller: null,
      results: [],
      query: "",
      activeIndex: -1,
      createArmed: false,
      lastResultsShown: false,
    };

    function setHiddenPerson(person) {
      hidden.value = person ? String(person.id) : "";
      if (selectedInput) selectedInput.value = person ? "1" : "";
      if (person) {
        if (createInput) createInput.value = "";
        state.createArmed = false;
      }
    }

    function resetCreate() {
      state.createArmed = false;
      if (createInput) createInput.value = "";
    }

    function closeMenu() {
      menu.hidden = true;
      menu.innerHTML = "";
      input.setAttribute("aria-expanded", "false");
      state.activeIndex = -1;
    }

    function showMessage(text, kind) {
      if (!text) {
        menu.hidden = true;
        menu.innerHTML = "";
        return;
      }
      menu.hidden = false;
      menu.innerHTML = "";
      const row = document.createElement("div");
      row.className = "person-ac-message" + (kind ? " " + kind : "");
      row.textContent = text;
      menu.appendChild(row);
      input.setAttribute("aria-expanded", "true");
    }

    function setStatus(text, isError) {
      status.textContent = text || "";
      status.classList.toggle("text-danger", Boolean(isError));
    }

    function addItem({ label, sub, onSelect, className, icon }) {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "person-ac-item" + (className ? " " + className : "");
      item.setAttribute("role", "option");
      item.dataset.acIndex = String(menu.querySelectorAll(".person-ac-item").length);
      const main = document.createElement("span");
      main.className = "person-ac-name";
      if (icon) {
        const badge = document.createElement("span");
        badge.className = "person-ac-icon";
        badge.textContent = icon;
        main.appendChild(badge);
        main.appendChild(document.createTextNode(" " + label));
      } else {
        main.textContent = label;
      }
      item.appendChild(main);
      if (sub) {
        const subEl = document.createElement("span");
        subEl.className = "person-ac-sub";
        subEl.textContent = sub;
        item.appendChild(subEl);
      }
      item.addEventListener("mousedown", (event) => event.preventDefault());
      item.addEventListener("click", (event) => {
        event.preventDefault();
        onSelect();
      });
      menu.appendChild(item);
      return item;
    }

    function resultSub(person) {
      const parts = [];
      if (person.father_name) parts.push("نام پدر: " + person.father_name);
      if (person.national_id_masked) parts.push("کد ملی: " + person.national_id_masked);
      return parts.join(" — ");
    }

    function selectPerson(person) {
      input.value = person.full_name;
      input.dataset.selectedName = person.full_name;
      input.dataset.pickedPerson = "1";
      setHiddenPerson(person);
      setStatus("شخص «" + person.full_name + "» انتخاب شد.", false);
      closeMenu();
      input.dispatchEvent(new Event("change", { bubbles: true }));
      input.focus();
    }

    function confirmCreate() {
      const name = input.value.replace(/\s+/g, " ").trim();
      if (!name) return;
      // شخص جدید فقط پس از ذخیره فرم و در تراکنش سرور ساخته می‌شود
      if (selectedInput) selectedInput.value = "";
      if (createInput) createInput.value = "1";
      input.dataset.pickedPerson = "0";
      state.createArmed = true;
      state.armedName = normalizeText(name);
      setStatus(
        "شخص جدید «" + name + "» پس از ذخیره فرم ثبت و به این رکورد متصل می‌شود.",
        false
      );
      closeMenu();
    }

    function render(container) {
      menu.innerHTML = "";
      menu.hidden = false;
      input.setAttribute("aria-expanded", "true");
      if (container) {
        menu.appendChild(container);
        return;
      }
      const exact = state.results.some(
        (person) => normalizeText(person.full_name) === normalizeText(state.query)
      );
      state.results.forEach((person) => {
        addItem({
          label: person.full_name,
          sub: resultSub(person),
          onSelect: () => selectPerson(person),
        });
      });
      if (!state.results.length) {
        const empty = document.createElement("div");
        empty.className = "person-ac-message";
        empty.textContent = "شخصی با این نام پیدا نشد.";
        menu.appendChild(empty);
      }
      if (!exact && !input.dataset.personNoCreate) {
        addItem({
          label: "ثبت شخص جدید",
          sub: state.results.length
            ? "ابتدا پیشنهادهای بالا را بررسی کنید"
            : "این شخص در سامانه ثبت نشده است",
          icon: "+",
          className: "person-ac-create",
          onSelect: () => {
            if (state.results.length && !state.createArmed) {
              state.createArmed = true;
              const warning = menu.querySelector(".person-ac-warning");
              if (warning) warning.hidden = false;
              const btn = menu.querySelector(".person-ac-create .person-ac-name");
              if (btn) btn.textContent = "+ با این وجود، ثبت شخص جدید";
              return;
            }
            confirmCreate();
          },
        });
        if (state.results.length) {
          const warning = document.createElement("div");
          warning.className = "person-ac-warning";
          warning.hidden = true;
          warning.textContent =
            "شخصانی با نام مشابه در سامانه وجود دارند. برای جلوگیری از ثبت تکراری، در صورت امکان یکی از آن‌ها را انتخاب کنید.";
          menu.appendChild(warning);
        }
      }
    }

    function search(query) {
      const reqId = ++state.seq;
      if (state.controller) state.controller.abort();
      state.controller = typeof AbortController !== "undefined" ? new AbortController() : null;
      state.lastResultsShown = true;
      showMessage("در حال جست‌وجو…", "person-ac-loading");
      const url = searchUrl + "?q=" + encodeURIComponent(query);
      fetch(url, {
        credentials: "same-origin",
        headers: { Accept: "application/json", "X-Requested-With": "XMLHttpRequest" },
        signal: state.controller ? state.controller.signal : undefined,
      })
        .then((response) => {
          if (!response.ok) throw new Error("search-failed");
          return response.json();
        })
        .then((data) => {
          // پاسخ درخواست قدیمی نباید جایگزین نتایج درخواست جدید شود
          if (reqId !== state.seq) return;
          state.results = Array.isArray(data.results) ? data.results : [];
          if (input.value.trim() !== query) return;
          if (!state.results.length && !data.ok) {
            showMessage("امکان جست‌وجو وجود ندارد.", "person-ac-error");
            return;
          }
          render(null);
        })
        .catch((error) => {
          if (error && error.name === "AbortError") return;
          if (reqId !== state.seq) return;
          state.results = [];
          showMessage("خطا در جست‌وجوی اشخاص. دوباره تلاش کنید.", "person-ac-error");
        });
    }

    function scheduleSearch() {
      const raw = input.value;
      const query = raw.trim();
      const normalized = normalizeText(query);
      const currentNorm = normalizeText(raw);
      if (state.timer) clearTimeout(state.timer);
      // اگر کاربر شخصی را از پیشنهادها انتخاب کرده و سپس نام را تغییر دهد، انتخاب باطل می‌شود
      if (input.dataset.pickedPerson === "1" && currentNorm !== normalizeText(input.dataset.selectedName || "")) {
        input.dataset.pickedPerson = "0";
        setHiddenPerson(null);
      }
      // تایپ مجدد پس از تأیید ثبت شخص جدید، آن تصمیم را باطل می‌کند
      if (state.createArmed && currentNorm !== (state.armedName || currentNorm)) resetCreate();
      if (!query) {
        // خالی کردن فیلد نام شخص یعنی حذف ارتباط با شخص
        setHiddenPerson(null);
        resetCreate();
      }
      if (normalized.length < MIN_LENGTH) {
        state.seq += 1;
        if (state.controller) state.controller.abort();
        state.results = [];
        closeMenu();
        setStatus(query ? "برای جست‌وجو حداقل ۳ حرف وارد کنید." : "", false);
        return;
      }
      state.query = query;
      setStatus("");
      state.timer = setTimeout(() => search(query), DEBOUNCE_MS);
    }

    function moveActive(delta) {
      const items = Array.from(menu.querySelectorAll(".person-ac-item"));
      if (!items.length) return;
      let next = state.activeIndex + delta;
      if (next < 0) next = items.length - 1;
      if (next >= items.length) next = 0;
      state.activeIndex = next;
      items.forEach((item, index) => item.classList.toggle("active", index === next));
      items[next].scrollIntoView({ block: "nearest" });
    }

    input.addEventListener("input", scheduleSearch);

    input.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown") {
        if (menu.hidden && state.results.length) render(null);
        if (!menu.hidden) {
          event.preventDefault();
          moveActive(1);
        }
      } else if (event.key === "ArrowUp") {
        if (!menu.hidden) {
          event.preventDefault();
          moveActive(-1);
        }
      } else if (event.key === "Enter") {
        if (!menu.hidden) {
          const items = menu.querySelectorAll(".person-ac-item");
          if (state.activeIndex >= 0 && items[state.activeIndex]) {
            event.preventDefault();
            items[state.activeIndex].click();
          } else if (state.results.length === 1) {
            event.preventDefault();
            selectPerson(state.results[0]);
          }
        }
      } else if (event.key === "Escape") {
        if (!menu.hidden) {
          event.preventDefault();
          closeMenu();
        }
      }
    });

    input.addEventListener("blur", () => {
      setTimeout(() => {
        if (!wrapper.contains(document.activeElement)) closeMenu();
      }, 180);
    });

    input.addEventListener("focus", () => {
      if (state.results.length && input.value.trim()) render(null);
    });

    // ویرایش رکورد: اگر نام متنی با نام پرونده شخص تفاوت دارد، بدون تصمیم کاربر تغییر نمی‌کند
    const initialName = input.dataset.personInitialName;
    if (hidden.value && initialName && normalizeText(input.value) !== normalizeText(initialName)) {
      setStatus(
        "نام ثبت‌شده در این رکورد با نام پرونده شخص («" +
          initialName +
          "») متفاوت است. بدون انتخاب یا تأیید شما بازنویسی نمی‌شود.",
        false
      );
    }
    if (initialName && hidden.value) {
      input.dataset.selectedName = initialName;
    }
  }

  function init() {
    document.querySelectorAll("input[data-person-autocomplete]").forEach(setupAutocomplete);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
  window.PersonAutocomplete = { init, normalizeText, toFa };
})();
