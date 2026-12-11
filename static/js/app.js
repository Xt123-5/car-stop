/* 全局工具：CSRF 请求、提示条、表单错误回填、模态框封装 */
(function () {
  "use strict";

  const csrfToken = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";

  function toast(message, type) {
    const stack = document.getElementById("toastStack");
    if (!stack) return;
    const el = document.createElement("div");
    el.className = "toast-item" + (type === "error" ? " err" : type === "warn" ? " warn" : "");
    el.textContent = message;
    stack.appendChild(el);
    setTimeout(function () {
      el.style.transition = "opacity .25s";
      el.style.opacity = "0";
      setTimeout(function () { el.remove(); }, 260);
    }, 3200);
  }

  async function post(url, data) {
    const form = data instanceof FormData ? data : toFormData(data || {});
    const response = await fetch(url, {
      method: "POST",
      headers: { "X-CSRFToken": csrfToken },
      body: form,
      credentials: "same-origin",
    });
    let payload;
    try {
      payload = await response.json();
    } catch (err) {
      throw new Error("服务返回异常（HTTP " + response.status + "）");
    }
    return payload;
  }

  function toFormData(obj) {
    const form = new FormData();
    Object.keys(obj).forEach(function (key) {
      const value = obj[key];
      if (value !== null && value !== undefined) form.append(key, value);
    });
    return form;
  }

  function clearErrors(formEl) {
    if (!formEl) return;
    formEl.querySelectorAll(".field-error").forEach(function (el) {
      el.style.display = "none";
      el.textContent = "";
    });
    formEl.querySelectorAll(".is-invalid").forEach(function (el) {
      el.classList.remove("is-invalid");
    });
  }

  function showErrors(formEl, errors) {
    if (!formEl || !errors) return;
    Object.keys(errors).forEach(function (field) {
      const box = formEl.querySelector('[data-error-for="' + field + '"]');
      const input = formEl.querySelector('[name="' + field + '"]');
      if (box) {
        box.textContent = errors[field].join("；");
        box.style.display = "block";
      }
      if (input) input.classList.add("is-invalid");
    });
  }

  function modal(id) {
    const el = document.getElementById(id);
    if (!el || !window.bootstrap) return null;
    return bootstrap.Modal.getOrCreateInstance(el);
  }

  function confirmAction(message) {
    return window.confirm(message);
  }

  // 分页跳转：支持输入页码直达，Enter 等同点击
  function gotoPage(pager) {
    const input = pager.querySelector(".pager-input");
    if (!input) return;
    const total = parseInt(pager.getAttribute("data-total"), 10) || 1;
    let target = parseInt(input.value, 10);
    if (!target || target < 1) target = 1;
    if (target > total) target = total;
    const qs = pager.getAttribute("data-qs") || "";
    window.location.href = "?page=" + target + (qs ? "&" + qs : "");
  }

  document.addEventListener("click", function (event) {
    const btn = event.target.closest(".pager-go");
    if (!btn) return;
    const pager = btn.closest(".pager");
    if (pager) gotoPage(pager);
  });

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Enter") return;
    const el = event.target;
    if (!el || !el.classList || !el.classList.contains("pager-input")) return;
    event.preventDefault();
    const pager = el.closest(".pager");
    if (pager) gotoPage(pager);
  });

  window.APP = {
    csrfToken: csrfToken,
    post: post,
    toast: toast,
    clearErrors: clearErrors,
    showErrors: showErrors,
    modal: modal,
    confirm: confirmAction,
    toFormData: toFormData,
  };
})();
