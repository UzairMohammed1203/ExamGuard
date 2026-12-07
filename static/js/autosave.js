/**
 * autosave.js
 * Debounced answer autosaving, navigator state updates, and manual submission.
 * Sends every answer change to the server and honors server deadline rejections.
 */

(function () {
  // Locate the exam configuration element rendered by the exam-taking template.
  const configEl = document.getElementById("exam-config");
  // Exit early when loaded on any page without an active exam configuration.
  if (!configEl) {
    return;
  }

  // Read endpoint URLs and CSRF token from data attributes.
  const autosaveUrl = configEl.dataset.autosaveUrl;
  const submitUrl = configEl.dataset.submitUrl;
  const resultUrl = configEl.dataset.resultUrl;
  const csrfToken = configEl.dataset.csrfToken;
  // Locate the status badge that gives the student feedback on save progress.
  const saveIndicator = document.getElementById("autosave-status");
  // Store per-question debounce timer IDs so fast typing only sends one request.
  const debounceTimers = new Map();
  // Track in-flight save promises so manual submit waits for pending saves to finish.
  const pendingSaves = new Set();

  /**
   * Update the small status badge next to the exam title.
   */
  function setSaveStatus(text, badgeClass) {
    // Skip if the indicator element is missing from the DOM.
    if (!saveIndicator) {
      return;
    }
    saveIndicator.textContent = text;
    saveIndicator.className = `badge ${badgeClass}`;
  }

  /**
   * Highlight the question number button in the navigator once an answer is non-empty.
   */
  function updateNavigatorState(questionId, hasContent) {
    // Find the matching navigator button by data attribute.
    const navBtn = document.querySelector(`.eg-question-nav-btn[data-question-id="${questionId}"]`);
    if (!navBtn) {
      return;
    }
    // Toggle the green answered class based on whether content is present.
    if (hasContent) {
      navBtn.classList.add("answered");
    } else {
      navBtn.classList.remove("answered");
    }
  }

  /**
   * Send a single question's answer to the server autosave endpoint.
   */
  async function sendAutosave(questionId, payload) {
    // Show immediate visual feedback while the request is in progress.
    setSaveStatus("Saving...", "bg-warning text-dark");

    // Wrap the fetch promise so submitExam can await all pending saves.
    const savePromise = (async function () {
      try {
        // Post the answer JSON with Django's required X-CSRFToken header.
        const response = await fetch(autosaveUrl, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken,
          },
          body: JSON.stringify({
            question_id: Number(questionId),
            selected_option_id: payload.selected_option_id || null,
            text_answer: payload.text_answer || "",
          }),
        });

        // Parse the server's JSON response.
        const data = await response.json();
        // Redirect to the result page if the server rejects the save due to deadline expiry.
        if (!data.ok && data.reason === "deadline") {
          window.location.href = data.redirect || resultUrl;
          return;
        }
        // Confirm save success to the student.
        if (data.ok) {
          setSaveStatus("Saved", "bg-success text-white");
        } else {
          setSaveStatus("Save failed", "bg-danger text-white");
        }
      } catch (error) {
        // Warn the student if the network request could not reach the server.
        setSaveStatus("Offline / retry", "bg-danger text-white");
      }
    })();

    // Register and later remove this promise from the active save set.
    pendingSaves.add(savePromise);
    await savePromise;
    pendingSaves.delete(savePromise);
  }

  /**
   * Schedule a debounced autosave for a question card.
   */
  function scheduleAutosave(questionId, payload, delayMs) {
    // Cancel any earlier timer for the same question so only the latest input is sent.
    if (debounceTimers.has(questionId)) {
      clearTimeout(debounceTimers.get(questionId));
    }
    // Start a fresh timer that fires after the requested debounce delay.
    const timerId = setTimeout(function () {
      debounceTimers.delete(questionId);
      sendAutosave(questionId, payload);
    }, delayMs);
    debounceTimers.set(questionId, timerId);
  }

  // Attach change listeners to every MCQ radio button on the exam page.
  document.querySelectorAll(".eg-mcq-option").forEach(function (radioEl) {
    // Save immediately (minimal 100ms debounce) when a student picks an MCQ option.
    radioEl.addEventListener("change", function () {
      const questionId = radioEl.dataset.questionId;
      updateNavigatorState(questionId, true);
      scheduleAutosave(
        questionId,
        { selected_option_id: Number(radioEl.value), text_answer: "" },
        100
      );
    });
  });

  // Attach input listeners to every short-answer and code textarea on the exam page.
  document.querySelectorAll(".eg-text-answer").forEach(function (textareaEl) {
    // Debounce typing by 600ms so rapid keystrokes do not flood the server.
    textareaEl.addEventListener("input", function () {
      const questionId = textareaEl.dataset.questionId;
      const value = textareaEl.value;
      updateNavigatorState(questionId, value.trim().length > 0);
      scheduleAutosave(
        questionId,
        { selected_option_id: null, text_answer: value },
        600
      );
    });
  });

  // Wire question navigator buttons to scroll smoothly to the chosen question card.
  document.querySelectorAll(".eg-question-nav-btn").forEach(function (navBtn) {
    // Scroll the target question card into view when its navigator number is clicked.
    navBtn.addEventListener("click", function () {
      const targetId = navBtn.dataset.targetId;
      const targetCard = document.getElementById(targetId);
      if (targetCard) {
        targetCard.scrollIntoView({ behavior: "auto", block: "start" });
      }
    });
  });

  // Locate the manual Submit Exam button.
  const submitBtn = document.getElementById("submit-exam-btn");
  if (submitBtn) {
    // Flush pending autosaves, confirm intent, and call the server submit endpoint.
    submitBtn.addEventListener("click", async function () {
      // Ask the student to confirm before finalizing their attempt.
      if (!window.confirm("Submit your exam now? You cannot change answers after submitting.")) {
        return;
      }

      // Disable the button right away to prevent double clicks.
      submitBtn.disabled = true;
      submitBtn.textContent = "Submitting...";

      // Flush any debounced typing timers immediately before calling submit.
      for (const [questionId, timerId] of debounceTimers.entries()) {
        clearTimeout(timerId);
        debounceTimers.delete(questionId);
        const textareaEl = document.querySelector(`.eg-text-answer[data-question-id="${questionId}"]`);
        if (textareaEl) {
          await sendAutosave(questionId, { selected_option_id: null, text_answer: textareaEl.value });
        }
      }

      // Wait for any already running autosave requests to complete.
      await Promise.all(Array.from(pendingSaves));

      try {
        // Ask the server to finalize the attempt and auto-grade MCQs.
        const response = await fetch(submitUrl, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken,
          },
          body: JSON.stringify({ reason: "manual" }),
        });
        // Redirect to the result page returned by the server.
        const data = await response.json();
        window.location.href = data.redirect || resultUrl;
      } catch (error) {
        // Re-enable the button if the network request fails so the student can retry.
        submitBtn.disabled = false;
        submitBtn.textContent = "Submit Exam";
        window.alert("Could not submit right now. Please try again.");
      }
    });
  }
})();
