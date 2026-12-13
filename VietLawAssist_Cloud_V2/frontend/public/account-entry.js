"use strict";

// This script enhances the server forms. All access checks stay on the server.
function issue(kind, value, other = "") {
  switch (kind) {
    case "username": {
      const name = value.trim().normalize("NFC");
      if (!name) return "Nhập tên đăng nhập.";
      if ([...name].length < 3 || [...name].length > 32)
        return "Tên đăng nhập cần từ 3 đến 32 ký tự.";
      if (!/^[\p{L}\p{N}][\p{L}\p{N}_.-]*$/u.test(name))
        return "Tên đăng nhập bắt đầu bằng chữ hoặc số. Chỉ dùng thêm dấu chấm, gạch ngang hoặc gạch dưới.";
      return "";
    }
    case "current":
      return value ? "" : "Nhập mật khẩu hiện tại.";
    case "new":
      if (!value) return "Nhập mật khẩu mới.";
      if ([...value].length < 8 || [...value].length > 128)
        return "Mật khẩu cần từ 8 đến 128 ký tự.";
      if (/[\p{C}\p{Z}]/u.test(value.replaceAll(" ", "")))
        return "Mật khẩu chứa ký tự không hiển thị được.";
      return "";
    case "confirm":
      if (!value) return "Vui lòng nhập lại mật khẩu.";
      return value === other ? "" : "Hai mật khẩu chưa khớp.";
    case "recovery":
      return value.trim() ? "" : "Nhập mã khôi phục của bạn.";
    default:
      return "";
  }
}

function advice(value) {
  if (!value || issue("new", value)) return "";
  if (new Set(value.toLowerCase()).size < 4 ||
      /^(?:12345678(?:90?)?|password|qwerty|matkhau|vietlaw|abcdefgh|letmein)[.!@#\d]*$/i.test(value.trim()))
    return "Mật khẩu dễ đoán. Hãy thử một cụm từ riêng, dài hơn.";
  return [...value].length < 12
    ? "Nên dùng ít nhất 12 ký tự và tránh dùng lại mật khẩu cũ."
    : "";
}

if (typeof document !== "undefined") {
  const mount = () => {
    const eye = (visible) => {
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("viewBox", "0 0 24 24");
      svg.setAttribute("aria-hidden", "true");
      const path = document.createElementNS(svg.namespaceURI, "path");
      path.setAttribute("d", visible
        ? "M3 3l18 18M10.5 5.2Q17 4 22 12q-1 2-3 4M6.4 6.4Q3.5 8 2 12q8 12 16 5.9M9.9 9.9a3 3 0 0 0 4.2 4.2"
        : "M2 12Q12 -2 22 12Q12 26 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z");
      svg.append(path);
      return svg;
    };
    const forms = document.querySelectorAll("form.form");
    const change = document.querySelector('form[action="/auth/change-password"]');
    const recovery = document.querySelector('form[action="/auth/recovery-code"]');
    if (change && recovery) {
      const tasks = [change, recovery].map(form => {
        const description = form.previousElementSibling;
        const heading = description?.previousElementSibling;
        return { form, description, heading };
      });
      if (tasks.every(task => task.description?.matches("p") && task.heading?.matches("h2"))) {
        const options = document.createElement("div");
        options.className = "access-choices";
        options.setAttribute("role", "group");
        options.setAttribute("aria-label", "Tùy chọn bảo mật");
        tasks[0].heading.before(options);
        function selectTask(active) {
          tasks.forEach((task, index) => {
            task.panel.hidden = index !== active;
            task.button.setAttribute("aria-pressed", String(index === active));
            if (task.panel.hidden) task.form.reset();
          });
        }
        tasks.forEach((task, index) => {
          const panel = document.createElement("section");
          panel.className = "access-task";
          panel.id = "account-task-" + index;
          panel.setAttribute("aria-label", task.heading.textContent);
          task.heading.before(panel);
          panel.append(task.heading, task.description, task.form);
          const button = document.createElement("button");
          button.type = "button";
          button.setAttribute("aria-controls", panel.id);
          button.textContent = task.heading.textContent;
          button.addEventListener("click", () => selectTask(index));
          options.append(button);
          Object.assign(task, { button, panel });
        });
        selectTask(location.pathname === recovery.getAttribute("action") ? 1 : 0);
      }
    }
    forms.forEach((form, index) => {
      const fields = [...form.querySelectorAll("input:not([type=hidden])")];
      const inputs = fields.filter(x => x.closest("label.field") &&
        ["text", "password", "email"].includes(x.type));
      if (!inputs.length || form.dataset.checked === "true") return;
      const register = form.getAttribute("action") === "/auth/register";
      const classify = x => {
        if (x.name === "username") return "username";
        if (x.name === "confirm") return "confirm";
        if (x.name === "code" || x.name === "recovery_code") return "recovery";
        if (x.autocomplete === "new-password" || x.name === "new_password" ||
            (register && x.name === "password")) return "new";
        return x.type === "password" ? "current" : "";
      };
      const password = inputs.find(x => classify(x) === "new");
      const touched = new Set();
      const notices = [];
      const checks = [];
      let sending = false;
      let submitted = false;
      inputs.forEach((field, position) => {
        const kind = classify(field);
        const label = field.closest("label.field");
        const id = "access-" + index + "-" + position;
        const wrapper = document.createElement("div");
        wrapper.className = "access-field";
        label.before(wrapper);
        wrapper.append(label);
        field.id ||= id;
        label.htmlFor = field.id;
        const fieldLabel = label.firstChild.textContent.trim();
        const hint = label.querySelector("small");
        const help = document.createElement("small");
        help.className = "access-error";
        help.id = id + "-error";
        help.setAttribute("aria-live", "polite");
        const descriptions = new Set((field.getAttribute("aria-describedby") || "").split(/\s+/).filter(Boolean));
        if (hint) {
          hint.id ||= id + "-hint";
          descriptions.add(hint.id);
          wrapper.append(hint);
        }
        wrapper.append(help);
        descriptions.add(help.id);
        let tip;
        if (kind === "new") {
          tip = document.createElement("small");
          tip.className = "access-tip";
          tip.id = id + "-tip";
          tip.setAttribute("aria-live", "polite");
          descriptions.add(tip.id);
          wrapper.append(tip);
        }
        field.setAttribute("aria-describedby", [...descriptions].join(" "));
        if (field.type === "password") {
          const toggle = document.createElement("button");
          toggle.type = "button";
          toggle.className = "access-reveal";
          toggle.setAttribute("aria-controls", field.id);
          const reveal = visible => {
            field.type = visible ? "text" : "password";
            const title = (visible ? "Ẩn " : "Hiện ") + fieldLabel.toLocaleLowerCase("vi");
            toggle.setAttribute("aria-label", title);
            toggle.title = title;
            toggle.replaceChildren(eye(visible));
          };
          field.spellcheck = false;
          field.setAttribute("autocapitalize", "none");
          field.setAttribute("autocorrect", "off");
          field.classList.add("access-secret");
          const group = document.createElement("div");
          group.className = "access-input field";
          label.after(group);
          group.append(field, toggle);
          toggle.addEventListener("click", () => reveal(field.type === "password"));
          reveal(false);
          notices.push(() => reveal(false));
        }
        const check = () => {
          const error = issue(kind, field.value, password?.value);
          if (error) field.setAttribute("aria-invalid", "true");
          else field.removeAttribute("aria-invalid");
          if (help.textContent !== error) help.textContent = error;
          if (tip) {
            const message = advice(field.value);
            if (tip.textContent !== message) tip.textContent = message;
          }
          return !error;
        };
        checks.push({ field, check });
        field.addEventListener("blur", () => {
          if (field.value || submitted) {
            touched.add(field);
            check();
          }
        });
        field.addEventListener("input", event => {
          if (event.isComposing) return;
          if (submitted || touched.has(field) || kind === "confirm" ||
              (kind === "new" && [...field.value].length >= 8)) {
            touched.add(field);
            check();
          }
          if (field === password) {
            const confirm = checks.find(row => row.field.name === "confirm");
            if (confirm && (submitted || touched.has(confirm.field))) confirm.check();
          }
        });
      });
      const banner = form.closest(".panel")?.querySelector(".error[role=alert]");
      if (banner && index === 0) {
        banner.tabIndex = -1;
        banner.focus();
        form.closest(".panel").addEventListener("input", () => {
          if (!banner.hasAttribute("data-persistent") && !/đã đủ|đợi|quá nhiều/i.test(banner.textContent))
            banner.hidden = true;
        }, { once: true });
      }
      form.addEventListener("reset", () => {
        touched.clear();
        submitted = false;
        notices.forEach(hide => hide());
        for (const { field } of checks) field.removeAttribute("aria-invalid");
        form.querySelectorAll(".access-error, .access-tip").forEach(el => { el.textContent = ""; });
      });
      form.addEventListener("submit", event => {
        if (sending) {
          event.preventDefault();
          return;
        }
        submitted = true;
        const invalid = checks.filter(row => !row.check());
        if (invalid.length || !form.checkValidity()) {
          event.preventDefault();
          if (invalid.length) invalid[0].field.focus();
          else form.reportValidity();
          return;
        }
        if (event.defaultPrevented) return;
        notices.forEach(hide => hide());
        sending = true;
        form.setAttribute("aria-busy", "true");
      });
      window.addEventListener("pagehide", () => {
        for (const { field } of checks) {
          if (field.classList.contains("access-secret")) field.value = "";
        }
        notices.forEach(hide => hide());
      });
      window.addEventListener("pageshow", () => {
        sending = false;
        form.removeAttribute("aria-busy");
      });
      document.addEventListener("visibilitychange", () => {
        if (document.hidden) notices.forEach(hide => hide());
      });
      form.dataset.checked = "true";
      form.noValidate = true;
    });
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount, { once: true });
  else mount();
}
