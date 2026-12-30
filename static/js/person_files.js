/* فایل‌های پیوست پرونده شخص: بارگذاری چندتایی، Drag & Drop، توضیحات مستقل و حذف تأییدی */
(function () {
  "use strict";

  const FA_DIGITS = ["۰", "۱", "۲", "۳", "۴", "۵", "۶", "۷", "۸", "۹"];
  function toFa(value) {
    return String(value).replace(/\d/g, (d) => FA_DIGITS[Number(d)]);
  }

  function fileExtension(name) {
    const parts = String(name || "").toLowerCase().split(".");
    return parts.length > 1 ? parts.pop() : "";
  }

  function formatSize(bytes) {
    const size = Number(bytes || 0);
    if (size < 1024) return toFa(size) + " بایت";
    if (size < 1024 * 1024) return toFa((size / 1024).toFixed(0)) + " کیلوبایت";
    return toFa((size / (1024 * 1024)).toFixed(1)) + " مگابایت";
  }

  function categoryFor(extension) {
    if (["dwg", "dxf"].includes(extension)) return "فایل‌های اتوکد";
    if (["kmz", "kml"].includes(extension)) return "فایل‌های Google Earth";
    return "سایر مستندات";
  }

  function initPersonForm() {
    const form = document.getElementById("personForm");
    if (!form) return;
    const zone = form.querySelector("[data-person-files-zone]");
    const input = form.querySelector('input[type="file"][name="person_files"]');
    const preview = form.querySelector("[data-person-files-preview]");
    const status = form.querySelector("[data-person-files-status]");
    const errorBox = form.querySelector("[data-person-files-error]");
    if (!zone || !input || !preview) return;

    const maxMb = Number(zone.dataset.maxMb || 20);
    const maxBytes = maxMb * 1024 * 1024;
    const allowed = String(zone.dataset.allowed || "")
      .split(",")
      .map((item) => item.trim().toLowerCase())
      .filter(Boolean);
    const entries = [];

    function showError(message) {
      if (!errorBox) return;
      if (!message) {
        errorBox.hidden = true;
        errorBox.textContent = "";
        return;
      }
      errorBox.hidden = false;
      errorBox.textContent = message;
    }

    function updateStatus() {
      if (!status) return;
      status.textContent = entries.length
        ? toFa(entries.length) + " فایل جدید آماده بارگذاری است."
        : "";
    }

    function syncHiddenDescriptions() {
      form.querySelectorAll("input[data-person-file-description]").forEach((el) => el.remove());
      entries.forEach((entry) => {
        const hidden = document.createElement("input");
        hidden.type = "hidden";
        hidden.name = "file_descriptions";
        hidden.value = entry.description;
        hidden.dataset.personFileDescription = "1";
        form.appendChild(hidden);
      });
    }

    function renderPreview() {
      preview.innerHTML = "";
      entries.forEach((entry, index) => {
        const col = document.createElement("div");
        col.className = "col-12 col-sm-6 col-lg-4";

        const card = document.createElement("div");
        card.className = "preview-card";

        const header = document.createElement("div");
        header.className = "d-flex flex-wrap align-items-center gap-2";
        const badge = document.createElement("span");
        badge.className = "badge-soft";
        badge.textContent = entry.extension ? entry.extension.toUpperCase() : "?";
        const name = document.createElement("span");
        name.className = "small text-break fw-semibold";
        name.title = entry.file.name;
        name.textContent = entry.file.name;
        header.append(badge, name);

        const meta = document.createElement("div");
        meta.className = "help-inline mt-1";
        meta.textContent = categoryFor(entry.extension) + " — " + formatSize(entry.file.size);

        const label = document.createElement("label");
        label.className = "form-label small mt-2 mb-1";
        label.textContent = "توضیحات این فایل";
        label.htmlFor = "new_person_file_desc_" + index;

        const textarea = document.createElement("textarea");
        textarea.className = "form-control form-control-sm";
        textarea.id = "new_person_file_desc_" + index;
        textarea.rows = 2;
        textarea.placeholder = "توضیح مستقل این فایل (اختیاری)";
        textarea.value = entry.description;
        textarea.addEventListener("input", () => {
          entry.description = textarea.value;
        });

        const removeBtn = document.createElement("button");
        removeBtn.type = "button";
        removeBtn.className = "btn btn-sm btn-outline-danger mt-2";
        removeBtn.textContent = "حذف از انتخاب";
        removeBtn.addEventListener("click", () => {
          entries.splice(index, 1);
          renderPreview();
          updateStatus();
        });

        card.append(header, meta, label, textarea, removeBtn);
        col.appendChild(card);
        preview.appendChild(col);
      });
    }

    function addFiles(fileList) {
      showError("");
      const files = Array.from(fileList || []);
      if (!files.length) return;
      const messages = [];
      let accepted = 0;

      files.forEach((file) => {
        const extension = fileExtension(file.name);
        if (!extension) {
          messages.push("فایل «" + file.name + "» پسوند معتبر ندارد.");
          return;
        }
        if (allowed.length && !allowed.includes(extension)) {
          messages.push("نوع فایل «" + file.name + "» مجاز نیست.");
          return;
        }
        if (file.size > maxBytes) {
          messages.push("حجم فایل «" + file.name + "» بیش از " + toFa(maxMb) + " مگابایت است.");
          return;
        }
        if (file.size === 0) {
          messages.push("فایل «" + file.name + "» خالی است.");
          return;
        }
        entries.push({ file, extension, description: "" });
        accepted += 1;
      });

      renderPreview();
      updateStatus();
      if (accepted) zone.classList.add("has-files");
      if (messages.length) showError(messages.join(" "));
    }

    zone.addEventListener("click", () => input.click());
    zone.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        input.click();
      }
    });
    input.addEventListener("change", () => {
      addFiles(input.files);
      input.value = "";
    });

    ["dragenter", "dragover"].forEach((eventName) => {
      zone.addEventListener(eventName, (event) => {
        event.preventDefault();
        event.stopPropagation();
        zone.classList.add("is-dragover");
      });
    });
    ["dragleave", "dragend"].forEach((eventName) => {
      zone.addEventListener(eventName, (event) => {
        event.preventDefault();
        zone.classList.remove("is-dragover");
      });
    });
    zone.addEventListener("drop", (event) => {
      event.preventDefault();
      event.stopPropagation();
      zone.classList.remove("is-dragover");
      if (event.dataTransfer && event.dataTransfer.files) {
        addFiles(event.dataTransfer.files);
      }
    });

    // همگام‌سازی فایل‌ها و توضیحات و تأیید حذف فایل‌های قبلی پیش از ارسال
    form.addEventListener(
      "submit",
      (event) => {
        const removed = form.querySelectorAll('input[name="remove_person_files"]:checked');
        if (removed.length) {
          const ok = window.confirm(
            "آیا از حذف " + toFa(removed.length) + " فایل انتخاب‌شده مطمئن هستید؟ این عمل قابل بازگشت نیست."
          );
          if (!ok) {
            event.preventDefault();
            event.stopImmediatePropagation();
            return;
          }
        }
        if (entries.length && typeof DataTransfer !== "undefined") {
          try {
            const transfer = new DataTransfer();
            entries.forEach((entry) => transfer.items.add(entry.file));
            input.files = transfer.files;
          } catch (error) {
            // در مرورگرهای قدیمی فایل‌ها مستقیماً از ورودی ارسال می‌شوند
          }
        }
        syncHiddenDescriptions();
      },
      true
    );
  }

  document.addEventListener("DOMContentLoaded", initPersonForm);
})();
