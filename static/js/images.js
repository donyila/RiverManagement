/* ماژول تصاویر: بارگذاری چندتایی، Drag & Drop، پیش‌نمایش، توضیحات هر تصویر و Lightbox */
(function () {
  "use strict";

  const FA_DIGITS = ["۰", "۱", "۲", "۳", "۴", "۵", "۶", "۷", "۸", "۹"];
  function toFa(value) {
    return String(value).replace(/\d/g, (d) => FA_DIGITS[Number(d)]);
  }

  const ALLOWED_TYPES = ["image/jpeg", "image/jpg", "image/png", "image/webp"];
  const ALLOWED_EXTENSIONS = ["jpg", "jpeg", "png", "webp"];

  function fileExtension(name) {
    const parts = String(name || "").toLowerCase().split(".");
    return parts.length > 1 ? parts.pop() : "";
  }

  /* ----------------------------------------- فرم ثبت/ویرایش مجموعه تصاویر */
  function initImagesForm() {
    const form = document.getElementById("imagesForm");
    if (!form) return;
    const zone = form.querySelector("[data-images-zone]");
    const input = form.querySelector('input[type="file"][name="images"]');
    const preview = form.querySelector("[data-images-preview]");
    const status = form.querySelector("[data-images-status]");
    const errorBox = form.querySelector("[data-images-error]");
    if (!zone || !input || !preview) return;

    const maxMb = Number(zone.dataset.maxMb || 5);
    const maxBytes = maxMb * 1024 * 1024;
    const maxImages = Number(zone.dataset.maxImages || 20);
    const existingCount = Number(zone.dataset.existing || 0);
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
      if (!entries.length) {
        status.textContent = "";
        return;
      }
      const total = existingCount + entries.length;
      status.textContent =
        toFa(entries.length) + " تصویر جدید انتخاب شد (مجموع: " + toFa(total) + " از " + toFa(maxImages) + ")";
    }

    function removedExistingCount() {
      return form.querySelectorAll('input[name="remove_photos"]:checked').length;
    }

    function capacityLeft() {
      return maxImages - Math.max(existingCount - removedExistingCount(), 0) - entries.length;
    }

    function syncHiddenDescriptions() {
      form.querySelectorAll("input[data-image-description-hidden]").forEach((el) => el.remove());
      entries.forEach((entry) => {
        const hidden = document.createElement("input");
        hidden.type = "hidden";
        hidden.name = "image_descriptions";
        hidden.value = entry.description;
        hidden.dataset.imageDescriptionHidden = "1";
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

        const img = document.createElement("img");
        img.src = entry.url;
        img.alt = entry.file.name;
        img.loading = "lazy";
        img.className = "preview-img";

        const name = document.createElement("div");
        name.className = "small text-truncate mt-2";
        name.title = entry.file.name;
        name.textContent = entry.file.name;

        const size = document.createElement("div");
        size.className = "help-inline";
        size.textContent = (entry.file.size / 1024).toFixed(0) + " کیلوبایت";

        const label = document.createElement("label");
        label.className = "form-label small mt-2 mb-1";
        label.textContent = "توضیحات تصویر";
        label.htmlFor = "new_photo_desc_" + index;

        const textarea = document.createElement("textarea");
        textarea.className = "form-control form-control-sm";
        textarea.id = "new_photo_desc_" + index;
        textarea.rows = 2;
        textarea.placeholder = "توضیح اختصاصی این تصویر (اختیاری)";
        textarea.value = entry.description;
        textarea.addEventListener("input", () => {
          entry.description = textarea.value;
        });

        const removeBtn = document.createElement("button");
        removeBtn.type = "button";
        removeBtn.className = "btn btn-sm btn-outline-danger mt-2";
        removeBtn.textContent = "حذف از انتخاب";
        removeBtn.addEventListener("click", () => {
          URL.revokeObjectURL(entry.url);
          entries.splice(index, 1);
          renderPreview();
          updateStatus();
        });

        card.append(img, name, size, label, textarea, removeBtn);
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
        const typeOk = ALLOWED_TYPES.includes((file.type || "").toLowerCase());
        const extOk = ALLOWED_EXTENSIONS.includes(extension);
        if (!typeOk && !extOk) {
          messages.push("فایل «" + file.name + "» تصویر مجاز نیست.");
          return;
        }
        if (!ALLOWED_EXTENSIONS.includes(extension)) {
          messages.push("فرمت فایل «" + file.name + "» مجاز نیست؛ فقط JPG، JPEG، PNG و WEBP.");
          return;
        }
        if (file.size > maxBytes) {
          messages.push("حجم تصویر «" + file.name + "» بیش از " + toFa(maxMb) + " مگابایت است.");
          return;
        }
        if (file.size === 0) {
          messages.push("فایل «" + file.name + "» خالی است.");
          return;
        }
        if (capacityLeft() <= 0) {
          messages.push("حداکثر " + toFa(maxImages) + " تصویر در هر مجموعه مجاز است.");
          return;
        }
        entries.push({ file, description: "", url: URL.createObjectURL(file) });
        accepted += 1;
      });

      renderPreview();
      updateStatus();
      if (accepted) {
        zone.classList.add("has-files");
      }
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

    form.querySelectorAll('input[name="remove_photos"]').forEach((checkbox) => {
      checkbox.addEventListener("change", updateStatus);
    });

    // همگام‌سازی فایل‌ها و توضیحات پیش از ارسال (در فاز capture تا پیش از نمایش overlay)
    form.addEventListener(
      "submit",
      (event) => {
        const removedExisting = removedExistingCount();
        if (!entries.length && existingCount - removedExisting <= 0) {
          event.preventDefault();
          event.stopImmediatePropagation();
          showError("حداقل یک تصویر را انتخاب کنید.");
          return;
        }
        if (capacityLeft() < 0) {
          event.preventDefault();
          event.stopImmediatePropagation();
          showError("حداکثر " + toFa(maxImages) + " تصویر در هر مجموعه مجاز است.");
          return;
        }
        if (entries.length && typeof DataTransfer !== "undefined") {
          try {
            const transfer = new DataTransfer();
            entries.forEach((entry) => transfer.items.add(entry.file));
            input.files = transfer.files;
          } catch (error) {
            // در مرورگرهای قدیمی فایل‌ها به‌صورت مستقیم از ورودی ارسال می‌شوند
          }
        }
        syncHiddenDescriptions();
      },
      true
    );
  }

  /* ------------------------------------------------------------- Lightbox */
  function initLightbox() {
    const lightbox = document.getElementById("lightbox");
    const items = Array.from(document.querySelectorAll("[data-lightbox-item]"));
    if (!lightbox || !items.length) return;

    const image = document.getElementById("lightboxImage");
    const title = document.getElementById("lightboxTitle");
    const description = document.getElementById("lightboxDescription");
    const prevBtn = lightbox.querySelector("[data-lightbox-prev]");
    const nextBtn = lightbox.querySelector("[data-lightbox-next]");
    let current = 0;

    function show(index) {
      current = (index + items.length) % items.length;
      const item = items[current];
      image.src = item.dataset.full || "";
      image.alt = item.dataset.title || "";
      title.textContent = item.dataset.title || "";
      description.textContent = item.dataset.description || "";
      description.hidden = !item.dataset.description;
      lightbox.hidden = false;
      document.body.classList.add("lightbox-open");
    }

    function close() {
      lightbox.hidden = true;
      image.src = "";
      document.body.classList.remove("lightbox-open");
    }

    items.forEach((item, index) => {
      item.addEventListener("click", () => show(index));
    });
    if (items.length <= 1) {
      if (prevBtn) prevBtn.hidden = true;
      if (nextBtn) nextBtn.hidden = true;
    }
    if (prevBtn) prevBtn.addEventListener("click", () => show(current - 1));
    if (nextBtn) nextBtn.addEventListener("click", () => show(current + 1));
    lightbox.querySelectorAll("[data-lightbox-close]").forEach((el) => {
      el.addEventListener("click", close);
    });
    document.addEventListener("keydown", (event) => {
      if (lightbox.hidden) return;
      if (event.key === "Escape") close();
      if (event.key === "ArrowLeft") show(current - 1);
      if (event.key === "ArrowRight") show(current + 1);
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    initImagesForm();
    initLightbox();
  });
})();
