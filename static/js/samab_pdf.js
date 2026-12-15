/* بارگذاری گزارش PDF ساماب و تکمیل خودکار فرم */
(function () {
  "use strict";

  const FA = ["۰", "۱", "۲", "۳", "۴", "۵", "۶", "۷", "۸", "۹"];
  const toFa = (value) => String(value).replace(/\d/g, (d) => FA[Number(d)]);

  function field(name) {
    return document.querySelector('form [name="' + name + '"]');
  }

  function setValue(name, value) {
    const input = field(name);
    // مقدار صفر («0») مقدار معتبر است و نباید نادیده گرفته شود
    if (!input || value === null || value === undefined || value === "") return;
    input.value = value;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function initDropZone() {
    const zone = document.querySelector("[data-samab-pdf-zone]");
    if (!zone) return;

    const input = zone.querySelector('input[type="file"]');
    const status = document.querySelector("[data-samab-pdf-status]");
    const endpoint = zone.dataset.samabPdfZone;
    const maxMb = Number(zone.dataset.maxMb || 10);
    const submitButton = document.querySelector('form button[type="submit"]');

    const say = (text, kind) => {
      status.className = "mt-2 small " + (kind === "error" ? "text-danger" : kind === "ok" ? "text-success" : "text-muted");
      status.textContent = text;
    };

    const busy = (isBusy) => {
      zone.classList.toggle("is-busy", isBusy);
      if (submitButton) submitButton.disabled = isBusy;
    };

    const attachToForm = (file) => {
      const fileInput = field("files");
      if (!fileInput || typeof DataTransfer === "undefined") return;
      const transfer = new DataTransfer();
      transfer.items.add(file);
      fileInput.files = transfer.files;
      fileInput.dispatchEvent(new Event("change", { bubbles: true }));
    };

    const csrf = () => {
      const token = document.querySelector('form input[name="csrfmiddlewaretoken"]');
      return token ? token.value : "";
    };

    const handleFile = async (file) => {
      if (!file) return;
      const isPdf = /\.pdf$/i.test(file.name) || file.type === "application/pdf";
      if (!isPdf) {
        say("فرمت فایل نامعتبر است؛ فقط فایل PDF پذیرفته می‌شود.", "error");
        return;
      }
      if (file.size > maxMb * 1024 * 1024) {
        say("حجم فایل بیش از حد مجاز (" + toFa(maxMb) + " مگابایت) است.", "error");
        return;
      }

      busy(true);
      say("در حال ارسال فایل به سرور…", "info");

      const body = new FormData();
      body.append("pdf", file);
      let response;
      try {
        response = await fetch(endpoint, {
          method: "POST",
          body: body,
          headers: { "X-CSRFToken": csrf() },
          credentials: "same-origin",
        });
      } catch (error) {
        busy(false);
        say("ارتباط با سرور برقرار نشد؛ می‌توانید فرم را دستی تکمیل کنید.", "error");
        return;
      }

      let payload = {};
      try {
        payload = await response.json();
      } catch (error) {
        payload = {};
      }

      if (!response.ok || !payload.ok) {
        busy(false);
        say(payload.error || "استخراج اطلاعات با خطا مواجه شد.", "error");
        return;
      }

      const data = payload.data || {};
      setValue("applicant_name", data.applicant_name);
      setValue("date", data.date);
      setValue("river", data.river);
      setValue("river_other", data.river_other);
      setValue("subscription_no", data.subscription_no);
      setValue("opinion_no", data.opinion_no);
      setValue("total_area", data.total_area);
      setValue("flood_plain_area", data.flood_plain_area);
      setValue("quantitative_buffer_area", data.quantitative_buffer_area);
      setValue("qualitative_buffer_area", data.qualitative_buffer_area);
      setValue("outside_buffer_area", data.outside_buffer_area);
      attachToForm(file);
      busy(false);
      say("اطلاعات گزارش استخراج و در فرم درج شد. لطفاً مقادیر را بررسی و در صورت نیاز اصلاح کنید.", "ok");
      const first = field("applicant_name");
      if (first) first.focus();
    };

    zone.addEventListener("click", (event) => {
      if (event.target !== input) input.click();
    });
    zone.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        input.click();
      }
    });
    input.addEventListener("change", () => {
      const file = input.files && input.files[0];
      handleFile(file);
      input.value = "";
    });

    ["dragenter", "dragover"].forEach((name) => {
      zone.addEventListener(name, (event) => {
        event.preventDefault();
        zone.classList.add("is-dragover");
      });
    });
    ["dragleave", "drop"].forEach((name) => {
      zone.addEventListener(name, (event) => {
        event.preventDefault();
        zone.classList.remove("is-dragover");
      });
    });
    zone.addEventListener("drop", (event) => {
      const files = event.dataTransfer && event.dataTransfer.files;
      handleFile(files && files[0]);
    });
  }

  document.addEventListener("DOMContentLoaded", initDropZone);
})();
