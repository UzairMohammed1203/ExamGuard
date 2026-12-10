/**
 * webcam.js
 * Powers two flows when exam.require_camera is enabled:
 * 1) Pre-exam camera permission & live preview test on the Instructions page.
 * 2) In-exam camera readiness checks (every 3s) and lightweight 480x360 JPEG
 *    snapshot uploads controlled by exam.snapshot_mode (off / on_violation / periodic).
 */

(function () {
  // Check if we are on the Instructions page camera-test box.
  const instructionsBox = document.getElementById("camera-check-box");
  if (instructionsBox && instructionsBox.dataset.requireCamera === "true") {
    const previewVideo = document.getElementById("camera-check-video");
    const statusMsg = document.getElementById("camera-check-status");
    const startBtn = document.getElementById("start-exam-btn");
    const retryBtn = document.getElementById("retry-camera-btn");

    /**
     * Request webcam access on instructions load and enable Start only when video is live.
     */
    async function runCameraCheck() {
      // Keep Start disabled while checking or when denied.
      if (startBtn) {
        startBtn.disabled = true;
      }
      if (statusMsg) {
        statusMsg.textContent = "Checking webcam access...";
        statusMsg.className = "small text-muted mt-2";
      }

      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        if (statusMsg) {
          statusMsg.textContent = "Webcam API unavailable. Use localhost or HTTPS in a supported browser.";
          statusMsg.className = "small text-danger mt-2";
        }
        return;
      }

      try {
        // Request video stream from the student's webcam.
        const stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
        if (previewVideo) {
          previewVideo.srcObject = stream;
        }
        if (statusMsg) {
          statusMsg.textContent = "Camera ready. You may start the exam.";
          statusMsg.className = "small text-success fw-semibold mt-2";
        }
        if (startBtn) {
          startBtn.disabled = false;
        }
      } catch (error) {
        if (statusMsg) {
          statusMsg.textContent =
            "Camera access was denied or no webcam was found. Please allow camera permission and click Retry Camera Check to start.";
          statusMsg.className = "small text-danger fw-semibold mt-2";
        }
      }
    }

    // Wire the Retry Camera Check button so students can grant permission and re-test.
    if (retryBtn) {
      retryBtn.addEventListener("click", runCameraCheck);
    }

    // Start the camera test immediately when the instructions page loads.
    runCameraCheck();
  }

  // Check if we are on the active exam-taking screen with camera proctoring enabled.
  const configEl = document.getElementById("exam-config");
  if (!configEl || configEl.dataset.requireCamera !== "true") {
    return;
  }

  // Read snapshot endpoint, mode, periodic interval (min 60s), and CSRF token from #exam-config.
  const snapshotUrl = configEl.dataset.snapshotUrl;
  const snapshotMode = configEl.dataset.snapshotMode || "on_violation";
  const intervalSeconds = Math.max(60, parseInt(configEl.dataset.snapshotInterval || "180", 10));
  const csrfToken = configEl.dataset.csrfToken;
  const examVideo = document.getElementById("exam-webcam-video");
  const examCanvas = document.getElementById("exam-webcam-canvas");
  let activeStream = null;

  /**
   * Report camera_off via proctor.js whenever the video track stops or permission fails.
   */
  function reportCameraOff() {
    if (window.ExamGuardProctor && typeof window.ExamGuardProctor.reportViolation === "function") {
      window.ExamGuardProctor.reportViolation("camera_off");
    }
  }

  /**
   * Capture a lightweight 480x360 JPEG (quality 0.5) frame and upload it to Django.
   */
  function captureAndUploadSnapshot() {
    if (snapshotMode === "off" || !activeStream || !examVideo || !examCanvas || !snapshotUrl) {
      return;
    }
    const tracks = activeStream.getVideoTracks();
    if (!tracks.length || tracks[0].readyState !== "live") {
      return;
    }

    // Draw current video frame onto a 480x360 off-screen canvas for smaller storage footprint.
    const ctx = examCanvas.getContext("2d");
    examCanvas.width = 480;
    examCanvas.height = 360;
    ctx.drawImage(examVideo, 0, 0, 480, 360);

    // Export JPEG at 0.5 quality and POST as multipart/form-data with X-CSRFToken.
    examCanvas.toBlob(
      async function (blob) {
        if (!blob) {
          return;
        }
        const formData = new FormData();
        formData.append("image", blob, `snapshot_${Date.now()}.jpg`);
        try {
          await fetch(snapshotUrl, {
            method: "POST",
            headers: {
              "X-CSRFToken": csrfToken,
            },
            body: formData,
          });
        } catch (error) {
          // Ignore transient upload errors; server cap and next trigger govern future uploads.
        }
      },
      "image/jpeg",
      0.5
    );
  }

  // Expose violation snapshot hook so proctor.js captures an image when snapshot_mode is 'on_violation'.
  window.ExamGuardWebcam = {
    onViolationRecorded: function () {
      if (snapshotMode === "on_violation") {
        captureAndUploadSnapshot();
      }
    },
  };

  /**
   * Acquire the webcam stream for the exam screen and start health + snapshot behavior.
   */
  async function startExamWebcam() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      reportCameraOff();
      return;
    }

    try {
      activeStream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
      if (examVideo) {
        examVideo.srcObject = activeStream;
      }

      // Schedule snapshot capture according to snapshot_mode while keeping camera monitoring active.
      if (snapshotMode === "on_violation") {
        // Take one baseline snapshot shortly after the exam starts.
        setTimeout(captureAndUploadSnapshot, 3000);
      } else if (snapshotMode === "periodic") {
        // Capture one snapshot every configured snapshot_interval_seconds.
        setInterval(captureAndUploadSnapshot, intervalSeconds * 1000);
      }
    } catch (error) {
      reportCameraOff();
    }

    // Check video track readyState every 3 seconds regardless of snapshot_mode.
    setInterval(function () {
      if (!activeStream) {
        reportCameraOff();
        return;
      }
      const tracks = activeStream.getVideoTracks();
      if (!tracks.length || tracks[0].readyState !== "live") {
        reportCameraOff();
      }
    }, 3000);
  }

  startExamWebcam();
})();
