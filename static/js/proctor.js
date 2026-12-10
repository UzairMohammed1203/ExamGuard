/**
 * proctor.js
 * Detects browser anti-cheating events (tab/window switch, fullscreen exit,
 * copy/paste/right-click), blocks questions with an overlay when fullscreen
 * is required and inactive (reporting a violation if still not fullscreen after 10s),
 * debounces repeats, and shows the warning modal or redirects on auto-submit.
 */

(function () {
  // Locate the exam configuration element rendered on the take-exam page.
  const configEl = document.getElementById("exam-config");
  if (!configEl) {
    return;
  }

  // Read exam proctoring flags and endpoint URLs from data attributes.
  const requireFullscreen = configEl.dataset.requireFullscreen === "true";
  const blockCopyPaste = configEl.dataset.blockCopyPaste === "true";
  const violationUrl = configEl.dataset.violationUrl;
  const resultUrl = configEl.dataset.resultUrl;
  const csrfToken = configEl.dataset.csrfToken;

  // Locate the Bootstrap warning modal, remaining-chances label, and blocking fullscreen overlay.
  const modalEl = document.getElementById("violation-warning-modal");
  const remainingEl = document.getElementById("violation-remaining-count");
  const typeLabelEl = document.getElementById("violation-type-label");
  const returnBtn = document.getElementById("return-to-exam-btn");
  const fullscreenOverlay = document.getElementById("fullscreen-blocking-overlay");
  const enterFullscreenBtn = document.getElementById("enter-fullscreen-btn");

  // Track last event timestamp (ms) per violation type for 2-second client debounce.
  const lastReportedAt = new Map();
  // Guard flag preventing duplicate redirects once termination starts.
  let isTerminated = false;
  // Arm immediate exit detection once fullscreen has been entered at least once.
  let fullscreenArmed = Boolean(document.fullscreenElement);
  // Hold the active 10-second timeout ID while the student is outside fullscreen.
  let fullscreenPenaltyTimer = null;

  // Human-friendly labels shown inside the warning popup modal.
  const VIOLATION_LABELS = {
    tab_switch: "Switching tabs or leaving the exam window",
    fullscreen_exit: "Not in fullscreen mode",
    copy_paste: "Using copy, paste, cut, or right-click",
    camera_off: "Webcam turned off or disconnected",
  };

  /**
   * Show or hide the blocking fullscreen overlay depending on current fullscreen state.
   */
  function syncFullscreenOverlay() {
    if (!requireFullscreen || !fullscreenOverlay) {
      return;
    }
    if (document.fullscreenElement) {
      fullscreenOverlay.classList.add("d-none");
    } else {
      fullscreenOverlay.classList.remove("d-none");
    }
  }

  /**
   * Clear any pending 10-second fullscreen penalty timer.
   */
  function clearFullscreenPenaltyTimer() {
    if (fullscreenPenaltyTimer !== null) {
      clearTimeout(fullscreenPenaltyTimer);
      fullscreenPenaltyTimer = null;
    }
  }

  /**
   * Schedule a fullscreen_exit violation if the student remains out of fullscreen for 10 seconds.
   */
  function scheduleFullscreenPenaltyTimer() {
    if (!requireFullscreen || isTerminated || document.fullscreenElement) {
      return;
    }
    if (fullscreenPenaltyTimer !== null) {
      return;
    }
    fullscreenPenaltyTimer = setTimeout(function () {
      fullscreenPenaltyTimer = null;
      if (!document.fullscreenElement && !isTerminated) {
        reportViolation("fullscreen_exit");
        // Keep checking every 10 seconds while they refuse to return to fullscreen.
        scheduleFullscreenPenaltyTimer();
      }
    }, 10000);
  }

  /**
   * Request fullscreen on the document root and clear overlay/timers when granted.
   */
  async function requestExamFullscreen() {
    if (!requireFullscreen || document.fullscreenElement) {
      syncFullscreenOverlay();
      return;
    }
    try {
      await document.documentElement.requestFullscreen();
      fullscreenArmed = true;
      clearFullscreenPenaltyTimer();
      syncFullscreenOverlay();
    } catch (error) {
      // Keep the blocking overlay visible and keep the 10-second timer running.
      syncFullscreenOverlay();
      scheduleFullscreenPenaltyTimer();
    }
  }

  /**
   * Display the Bootstrap warning modal with remaining violation chances.
   */
  function showWarningModal(violationType, remaining) {
    if (remainingEl) {
      remainingEl.textContent = String(remaining);
    }
    if (typeLabelEl) {
      typeLabelEl.textContent = VIOLATION_LABELS[violationType] || violationType;
    }
    if (modalEl && window.bootstrap) {
      const modalInstance = window.bootstrap.Modal.getOrCreateInstance(modalEl);
      modalInstance.show();
    }
  }

  /**
   * Debounce and report a proctoring violation to the server violation endpoint.
   */
  async function reportViolation(violationType) {
    // Stop reporting once the server has triggered termination.
    if (isTerminated || !violationUrl) {
      return;
    }

    // Ignore duplicate events of the same type within 2 seconds (existing debounce).
    const nowMs = Date.now();
    const lastMs = lastReportedAt.get(violationType) || 0;
    if (nowMs - lastMs < 2000) {
      return;
    }
    lastReportedAt.set(violationType, nowMs);

    // Notify webcam.js in case snapshot_mode is 'on_violation'.
    if (window.ExamGuardWebcam && typeof window.ExamGuardWebcam.onViolationRecorded === "function") {
      window.ExamGuardWebcam.onViolationRecorded();
    }

    try {
      // Send the violation type as JSON with Django's X-CSRFToken header.
      const response = await fetch(violationUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({ type: violationType }),
      });
      if (!response.ok) {
        return;
      }

      const data = await response.json();
      // Redirect immediately to the result page when the server reaches max_violations.
      if (data.terminate) {
        isTerminated = true;
        clearFullscreenPenaltyTimer();
        window.location.href = data.redirect || resultUrl;
        return;
      }
      // Otherwise show the warning popup with remaining chances.
      if (data.warn) {
        showWarningModal(violationType, data.remaining);
      }
    } catch (error) {
      // Keep the exam session running if a single network call fails transiently.
    }
  }

  // Expose reportViolation so webcam.js can report camera_off using the same debounced pipeline.
  window.ExamGuardProctor = {
    reportViolation: reportViolation,
  };

  // Detect tab switches via document visibility changes.
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) {
      reportViolation("tab_switch");
    }
  });

  // Detect switching to another window via window blur events.
  window.addEventListener("blur", function () {
    reportViolation("tab_switch");
  });

  // Configure fullscreen enforcement when enabled by the teacher for this exam.
  if (requireFullscreen) {
    syncFullscreenOverlay();
    // Try entering fullscreen automatically; otherwise overlay + 10s grace timer stay active.
    requestExamFullscreen();
    if (!document.fullscreenElement) {
      scheduleFullscreenPenaltyTimer();
    }

    // Wire the overlay's Enter Fullscreen button so clicking enters fullscreen immediately.
    if (enterFullscreenBtn) {
      enterFullscreenBtn.addEventListener("click", function () {
        requestExamFullscreen();
      });
    }

    // Listen for fullscreen changes: clear timer on enter, block + report on exit.
    document.addEventListener("fullscreenchange", function () {
      if (document.fullscreenElement) {
        fullscreenArmed = true;
        clearFullscreenPenaltyTimer();
        syncFullscreenOverlay();
      } else {
        syncFullscreenOverlay();
        if (fullscreenArmed) {
          reportViolation("fullscreen_exit");
        }
        scheduleFullscreenPenaltyTimer();
      }
    });
  }

  // Wire the warning modal's "Return to Exam" button to restore fullscreen if required.
  if (returnBtn) {
    returnBtn.addEventListener("click", function () {
      if (requireFullscreen) {
        requestExamFullscreen();
      }
    });
  }

  // Block copy, paste, cut, right-click, and text selection ONLY when block_copy_paste is on.
  if (blockCopyPaste) {
    ["copy", "paste", "cut", "contextmenu"].forEach(function (eventName) {
      // Prevent default browser clipboard/menu action and report the copy_paste violation.
      document.addEventListener(eventName, function (event) {
        event.preventDefault();
        reportViolation("copy_paste");
      });
    });

    // Disable text selection on question prompt cards while keeping textareas editable.
    const questionsCol = document.getElementById("exam-questions-column");
    if (questionsCol) {
      questionsCol.classList.add("eg-no-select");
    }
  }
})();
