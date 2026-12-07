/**
 * proctor.js
 * Detects browser anti-cheating events (tab/window switch, fullscreen exit,
 * copy/paste/right-click), debounces repeats, reports them to the server,
 * and shows the warning modal or redirects on auto-submit termination.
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

  // Locate the Bootstrap warning modal, remaining-chances label, and fullscreen prompt elements.
  const modalEl = document.getElementById("violation-warning-modal");
  const remainingEl = document.getElementById("violation-remaining-count");
  const typeLabelEl = document.getElementById("violation-type-label");
  const returnBtn = document.getElementById("return-to-exam-btn");
  const fullscreenOverlay = document.getElementById("fullscreen-required-banner");
  const enterFullscreenBtn = document.getElementById("enter-fullscreen-btn");

  // Track last event timestamp (ms) per violation type for 2-second client debounce.
  const lastReportedAt = new Map();
  // Guard flag preventing duplicate redirects once termination starts.
  let isTerminated = false;
  // Arm fullscreen exit detection only after the browser actually enters fullscreen once.
  let fullscreenArmed = Boolean(document.fullscreenElement);

  // Human-friendly labels shown inside the warning popup modal.
  const VIOLATION_LABELS = {
    tab_switch: "Switching tabs or leaving the exam window",
    fullscreen_exit: "Exiting fullscreen mode",
    copy_paste: "Using copy, paste, cut, or right-click",
    camera_off: "Webcam turned off or disconnected",
  };

  /**
   * Request fullscreen on the document root if supported and not already active.
   */
  async function requestExamFullscreen() {
    if (!requireFullscreen || document.fullscreenElement) {
      return;
    }
    try {
      await document.documentElement.requestFullscreen();
      fullscreenArmed = true;
      if (fullscreenOverlay) {
        fullscreenOverlay.classList.add("d-none");
      }
    } catch (error) {
      // Show the prompt banner if the browser requires a direct button click gesture.
      if (fullscreenOverlay) {
        fullscreenOverlay.classList.remove("d-none");
      }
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

    // Ignore duplicate events of the same type within 2 seconds (Section 12.3).
    const nowMs = Date.now();
    const lastMs = lastReportedAt.get(violationType) || 0;
    if (nowMs - lastMs < 2000) {
      return;
    }
    lastReportedAt.set(violationType, nowMs);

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
    // Try entering fullscreen automatically; show prompt banner if a click gesture is required.
    requestExamFullscreen();

    // Wire the fullscreen prompt button so a single student click enters fullscreen cleanly.
    if (enterFullscreenBtn) {
      enterFullscreenBtn.addEventListener("click", function () {
        requestExamFullscreen();
      });
    }

    // Listen for fullscreen changes and record a violation when the student exits fullscreen.
    document.addEventListener("fullscreenchange", function () {
      if (document.fullscreenElement) {
        fullscreenArmed = true;
        if (fullscreenOverlay) {
          fullscreenOverlay.classList.add("d-none");
        }
      } else if (fullscreenArmed) {
        reportViolation("fullscreen_exit");
        if (fullscreenOverlay) {
          fullscreenOverlay.classList.remove("d-none");
        }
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

  // Block copy, paste, cut, and context-menu events when enabled by the exam rules.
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
