/* 进出场页面共用逻辑：抓拍 → 识别 → 人工确认 → 通行判定 → 结算/收款 */
(function () {
  "use strict";

  function init(options) {
    const direction = options.direction; // "in" | "out"
    const threshold = options.threshold || 0.8;

    const $ = function (id) { return document.getElementById(id); };
    const laneSelect = $("laneSelect");
    const video = $("video");
    const placeholder = $("camPlaceholder");
    const shotPreview = $("shotPreview");
    const shotImg = $("shotImg");
    const readout = $("readout");
    const plateInput = $("plateInput");
    const resultBox = $("resultBox");
    const btnStart = $("btnStart");
    const btnShot = $("btnShot");
    const btnRetake = $("btnRetake");
    const fileInput = $("fileInput");

    if (!laneSelect || !video) return;

    const capture = window.createCapture({ video: video, placeholder: placeholder });
    let shot = { image_path: "", confidence: 0, source: "auto", plate: "" };

    function setReadout(lines) {
      readout.innerHTML = lines;
    }

    function resetShot() {
      shot = { image_path: "", confidence: 0, source: "auto", plate: "" };
      shotPreview.style.display = "none";
      btnRetake.style.display = "none";
      btnShot.style.display = "";
    }

    // ---------------- 摄像头
    if (btnStart) {
      btnStart.addEventListener("click", async function () {
        try {
          await capture.start();
          btnStart.style.display = "none";
          setReadout("摄像头已开启，对准车头后点击<b>抓拍识别</b>");
        } catch (err) {
          APP.toast(err.message, "error");
          setReadout("摄像头不可用：" + err.message);
        }
      });
    }

    if (btnRetake) {
      btnRetake.addEventListener("click", function () {
        resetShot();
        setReadout("已清除上一条抓拍，请重新抓拍");
      });
    }

    async function uploadBlob(blob) {
      const form = new FormData();
      form.append("image", blob, "capture.jpg");
      form.append("lane_id", laneSelect.value);
      setReadout("正在上传并识别…");
      let payload;
      try {
        payload = await APP.post("/api/recognize/", form);
      } catch (err) {
        setReadout('<span style="color:#FCA5A5">' + err.message + "</span>");
        return;
      }
      if (!payload.status) {
        setReadout('<span style="color:#FCA5A5">识别失败：' + (payload.error || "未知错误") + "</span>");
        return;
      }
      applyResult(payload.data, blob);
    }

    function applyResult(data, blob) {
      shot.image_path = data.image_path || "";
      shot.confidence = data.confidence || 0;
      shot.plate = data.plate || "";
      shot.source = data.plate ? "auto" : "manual";

      if (blob) {
        shotImg.src = URL.createObjectURL(blob);
        shotPreview.style.display = "block";
      } else if (data.image_url) {
        shotImg.src = data.image_url;
        shotPreview.style.display = "block";
      }
      btnRetake.style.display = "";
      btnShot.style.display = "none";

      const lines = [];
      lines.push("引擎：<b>" + (data.engine === "none" ? "未安装（降级人工）" : data.engine) + "</b>　耗时：<b>" + data.elapsed_ms + " ms</b>");
      if (data.plate) {
        lines.push("车牌：<b>" + data.plate + "</b>　置信度：<b>" + (data.confidence * 100).toFixed(1) + "%</b>");
        if (data.confidence < threshold) {
          lines.push('<span style="color:#FCD34D">置信度低于阈值 ' + (threshold * 100).toFixed(0) + "%，请人工核对车牌后再放行</span>");
        }
      } else {
        lines.push('<span style="color:#FCD34D">' + (data.message || "未识别到车牌") + "</span>");
      }
      setReadout(lines.join("<br>"));

      if (data.plate) {
        plateInput.value = data.plate;
      }
      plateInput.focus();
    }

    if (btnShot) {
      btnShot.addEventListener("click", async function () {
        if (!capture.isRunning()) {
          APP.toast("请先开启摄像头，或使用「上传图片」", "warn");
          return;
        }
        try {
          const blob = await capture.snapshot();
          await uploadBlob(blob);
        } catch (err) {
          APP.toast(err.message, "error");
        }
      });
    }

    if (fileInput) {
      fileInput.addEventListener("change", async function () {
        const file = fileInput.files && fileInput.files[0];
        if (!file) return;
        await uploadBlob(file);
        fileInput.value = "";
      });
    }

    // 演示用：轮换载入内置样例车牌图，走同一套上传 → 识别流程
    const btnDemo = $("btnDemo");
    if (btnDemo) {
      const demoList = (btnDemo.dataset.demoList || "")
        .split(",")
        .map(function (s) { return s.trim(); })
        .filter(Boolean);
      let demoIndex = 0;
      btnDemo.addEventListener("click", async function () {
        if (!demoList.length) return;
        const src = demoList[demoIndex % demoList.length];
        demoIndex += 1;
        btnDemo.disabled = true;
        setReadout("正在载入第 " + demoIndex + " 张样例图…");
        try {
          const resp = await fetch(src, { cache: "no-store" });
          if (!resp.ok) throw new Error("样例图不存在");
          const blob = await resp.blob();
          await uploadBlob(blob);
          btnDemo.textContent = "换一张样例（" + demoIndex + "/" + demoList.length + "）";
        } catch (err) {
          setReadout('<span style="color:#FCA5A5">载入样例失败：' + err.message + "</span>");
        } finally {
          btnDemo.disabled = false;
        }
      });
    }

    // ---------------- 确认通行
    const btnConfirm = $("btnConfirm");
    if (btnConfirm) {
      btnConfirm.addEventListener("click", async function () {
        const plate = (plateInput.value || "").trim().toUpperCase();
        if (!plate) {
          APP.toast("请先录入车牌号", "warn");
          plateInput.focus();
          return;
        }
        const source = shot.plate && shot.plate === plate ? "auto" : "manual";
        const form = new FormData();
        form.append("plate", plate);
        form.append("lane_id", laneSelect.value);
        form.append("image_path", shot.image_path);
        form.append("confidence", shot.confidence);
        form.append("source", source);

        btnConfirm.disabled = true;
        let payload;
        try {
          payload = await APP.post("/api/passage/", form);
        } catch (err) {
          APP.toast(err.message, "error");
          btnConfirm.disabled = false;
          return;
        }
        btnConfirm.disabled = false;

        if (!payload.status) {
          const box = document.querySelector('[data-error-for="plate"]');
          if (box) {
            box.textContent = payload.error || "操作失败";
            box.style.display = "block";
          }
          APP.toast(payload.error || "操作失败", "error");
          return;
        }
        render(payload.data);
      });
    }

    const btnClear = $("btnClear");
    if (btnClear) {
      btnClear.addEventListener("click", function () {
        plateInput.value = "";
        resultBox.innerHTML = "";
        resetShot();
        setReadout("已清空，可以开始下一次");
      });
    }

    function pill(status, label) {
      return '<span class="pill st-' + status + '">' + label + "</span>";
    }

    function render(data) {
      const action = data.action;
      if (action === "ENTRY") {
        const r = data.record;
        resultBox.innerHTML =
          '<div class="result-card ok">' +
          '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">' +
          '<span class="plate">' + r.plate + "</span>" + pill("in", "在场") + "</div>" +
          '<div style="margin-top:9px;font-size:12.5px;line-height:1.9;color:#334155">' +
          "入场时间：<b>" + r.entry_time + "</b><br>" +
          "计费类型：<b>" + (data.billing_type || "临停") + "</b>" +
          (data.card ? "（" + data.card + "）" : "") + "</div>" +
          '<div class="notice-line" style="margin-top:10px">' + data.message + "</div></div>";
        APP.toast("进场成功：" + r.plate);
            } else if (action === "EXIT") {
        const r = data.record;
        const cls = r.status === "unpaid" ? "warn" : "ok";
        resultBox.innerHTML =
          '<div class="result-card ' + cls + '">' +
          '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">' +
          '<span class="plate">' + r.plate + "</span>" + pill(r.status, r.status_label) + "</div>" +
          '<div style="margin-top:9px;font-size:12.5px;line-height:1.9;color:#334155">' +
          "出场时间：<b>" + r.exit_time + "</b><br>" +
          "停车时长：<b>" + r.duration_minutes + " 分钟</b><br>" +
          "应收金额：<b style='font-size:18px;color:#B45309'>" + r.payable_amount + " 元</b></div>" +
          '<pre class="readout" style="margin-top:10px;white-space:pre-wrap">' + r.billing_detail + "</pre>" +
          (r.status === "unpaid"
            ? '<button class="btn btn-primary btn-block" style="margin-top:10px" id="btnPay" data-id="' + r.id + '">确认收款并放行</button>'
            : '<div class="notice-line" style="margin-top:10px">无需收款，可直接放行</div>') +
          "</div>";

        const payBtn = document.getElementById("btnPay");
        if (payBtn) {
          payBtn.addEventListener("click", async function () {
            const method = window.prompt("收款方式（现金 / 微信 / 支付宝 / 银行卡）", "现金");
            if (method === null) return;
            const fd = new FormData();
            fd.append("id", payBtn.dataset.id);
            fd.append("method", method || "现金");
            const res = await APP.post("/api/pay/", fd);
            if (res.status) {
              APP.toast("收款成功，已放行");
              payBtn.outerHTML = '<div class="notice-line" style="margin-top:10px">已完成收款：' + res.data.record.paid_amount + " 元（" + (method || "现金") + "）</div>";
            } else {
              APP.toast(res.error, "error");
            }
          });
        }
        APP.toast("出场结算完成：" + r.plate);
} else if (action === "IDEMPOTENT") {
        resultBox.innerHTML = '<div class="result-card warn"><div style="font-size:13px;color:#92400E">' +
          data.message + "</div>" +
          (data.record ? '<div style="margin-top:8px"><span class="plate">' + data.record.plate + "</span> " +
            pill(data.record.status, data.record.status_label) + "</div>" : "") +
          "</div>";
        APP.toast("重复请求已被幂等拦截", "warn");
      } else if (action === "DUP_ENTRY") {
        resultBox.innerHTML = '<div class="result-card bad"><div style="font-weight:700;color:#991B1B">重复入场 · 已记异常</div>' +
          '<div style="margin-top:6px;font-size:12.5px;line-height:1.8;color:#7F1D1D">' + data.message + "</div></div>";
        APP.toast("该车仍在场，已写入异常台账", "error");
      } else if (action === "LOT_FULL") {
        resultBox.innerHTML = '<div class="result-card bad"><div style="font-weight:700;color:#991B1B">车位已满 · 拒绝入场</div>' +
          '<div style="margin-top:6px;font-size:12.5px;color:#7F1D1D">' + data.message + "</div></div>";
        APP.toast("车位已满，已记异常", "error");
      } else if (action === "NO_ENTRY") {
        resultBox.innerHTML =
          '<div class="result-card bad"><div style="font-weight:700;color:#991B1B">无入场记录 · 已记异常</div>' +
          '<div style="margin-top:6px;font-size:12.5px;color:#7F1D1D">' + data.message + "</div></div>" +
          '<div id="supplementBox" style="margin-top:10px">' +
          '<label class="field-label">补录入场时间</label>' +
          '<input type="datetime-local" class="form-control" id="suppEntryTime">' +
          '<button class="btn btn-primary btn-block" style="margin-top:8px" id="btnSupp">补录并结算</button></div>';

        document.getElementById("btnSupp").addEventListener("click", async function () {
          const value = document.getElementById("suppEntryTime").value;
          if (!value) { APP.toast("请选择入场时间", "warn"); return; }
          const fd = new FormData();
          fd.append("plate", plateInput.value.trim().toUpperCase());
          fd.append("entry_time", value);
          fd.append("lane_id", laneSelect.value);
          fd.append("image_path", shot.image_path);
          const res = await APP.post("/api/supplement/", fd);
          if (!res.status) { APP.toast(res.error, "error"); return; }
          const r = res.data.record;
          APP.toast("补录成功，应收 " + r.payable_amount + " 元");
          resultBox.innerHTML =
            '<div class="result-card warn"><div style="display:flex;justify-content:space-between;align-items:center">' +
            '<span class="plate">' + r.plate + "</span>" + pill(r.status, r.status_label) + "</div>" +
            '<div style="margin-top:8px;font-size:12.5px;line-height:1.9;color:#334155">入场（补录）：<b>' + r.entry_time +
            "</b><br>出场：<b>" + r.exit_time + "</b><br>应收：<b>" + r.payable_amount + " 元</b></div>" +
            '<pre class="readout" style="margin-top:10px;white-space:pre-wrap">' + r.billing_detail + "</pre>" +
            '<button class="btn btn-primary btn-block" style="margin-top:10px" id="btnPay2" data-id="' + r.id + '">确认收款并放行</button></div>';
          const btn2 = document.getElementById("btnPay2");
          if (btn2) {
            btn2.addEventListener("click", async function () {
              const fd2 = new FormData();
              fd2.append("id", r.id);
              fd2.append("method", "现金");
              const res2 = await APP.post("/api/pay/", fd2);
              if (res2.status) { APP.toast("收款成功"); btn2.outerHTML = '<div class="notice-line" style="margin-top:10px">已收款</div>'; }
              else { APP.toast(res2.error, "error"); }
            });
          }
        });
        APP.toast("无入场记录，请补录", "warn");
      } else {
        resultBox.innerHTML = '<div class="result-card">' + (data.message || "操作完成") + "</div>";
      }
    }

    setReadout("等待抓拍…（方向：" + (direction === "in" ? "入口" : "出口") + "）");
  }

  window.initPassage = init;
})();
