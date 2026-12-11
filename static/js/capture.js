/* 摄像头抓拍：getUserMedia → canvas → JPEG Blob
   注意：getUserMedia 只在 https 或 localhost/127.0.0.1 下可用。 */
(function () {
  "use strict";

  function createCapture(options) {
    const video = options.video;
    const canvas = options.canvas || document.createElement("canvas");
    const placeholder = options.placeholder;
    let stream = null;

    function explainCameraError(err) {
      const name = err && err.name ? err.name : "";
      if (name === "NotAllowedError" || name === "PermissionDeniedError") {
        return "摄像头权限被拒绝：点浏览器地址栏左侧的锁或摄像头图标，把「摄像头」改为“允许”，再刷新页面重试";
      }
      if (name === "NotFoundError" || name === "DevicesNotFoundError") {
        return "系统没有检测到摄像头设备，可用「载入样例」或「上传图片」继续演示";
      }
      if (name === "NotReadableError" || name === "TrackStartError") {
        return "摄像头被其他程序占用（微信、钉钉、相机等），关掉那些程序后重试";
      }
      if (name === "OverconstrainedError") {
        return "摄像头不支持请求的分辨率，换用其他摄像头或降低分辨率";
      }
      return (err && err.message) || String(err);
    }

    async function start() {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        throw new Error("当前浏览器不支持摄像头（需要 Chrome/Edge，且用 127.0.0.1 访问）");
      }
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { width: { ideal: 1280 }, height: { ideal: 720 } },
          audio: false,
        });
      } catch (err) {
        throw new Error(explainCameraError(err));
      }
      video.srcObject = stream;
      await video.play();
      if (placeholder) placeholder.style.display = "none";
      return true;
    }

    function stop() {
      if (stream) {
        stream.getTracks().forEach(function (t) { t.stop(); });
        stream = null;
      }
    }

    function isRunning() {
      return !!stream;
    }

    function snapshot(type, quality) {
      if (!video.videoWidth) throw new Error("摄像头还没有画面，请先开启摄像头");
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      const ctx = canvas.getContext("2d");
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      return new Promise(function (resolve) {
        canvas.toBlob(function (blob) { resolve(blob); }, type || "image/jpeg", quality || 0.92);
      });
    }

    return { start: start, stop: stop, snapshot: snapshot, isRunning: isRunning, canvas: canvas };
  }

  window.createCapture = createCapture;
})();
