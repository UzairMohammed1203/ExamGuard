/**
 * exam_timer.js
 * Server-authoritative display countdown for an in-progress exam attempt.
 * The server owns the real deadline; this script only displays remaining time,
 * re-syncs with the server every 30 seconds, and triggers auto-submit at zero.
 */

(function () {
  // Read configuration values attached to the exam container element in the template.
  const configEl = document.getElementById("exam-config");
  // Exit early if this page is not the active exam screen.
  if (!configEl) {
    return;
  }

  // Parse the initial remaining seconds provided by the server on page render.
  let secondsLeft = parseInt(configEl.dataset.secondsLeft || "0", 10);
  // Read the server endpoints and CSRF token from data attributes.
  const timeSyncUrl = configEl.dataset.timeUrl;
  const submitUrl = configEl.dataset.submitUrl;
  const csrfToken = configEl.dataset.csrfToken;
  // Locate the badge element where the formatted countdown is shown.
  const timerDisplay = document.getElementById("exam-timer-display");
  // Guard flag so auto-submit runs at most once when the timer reaches zero.
  let hasSubmitted = false;

  /**
   * Format a non-negative integer number of seconds as HH:MM:SS or MM:SS.
   */
  function formatTime(totalSeconds) {
    // Clamp negative values to zero so the UI never displays negative time.
    const safeSeconds = Math.max(0, totalSeconds);
    // Compute hours, minutes, and remaining seconds.
    const hours = Math.floor(safeSeconds / 3600);
    const minutes = Math.floor((safeSeconds % 3600) / 60);
    const seconds = safeSeconds % 60;
    // Pad minutes and seconds to two digits for steady tabular width.
    const mm = String(minutes).padStart(2, "0");
    const ss = String(seconds).padStart(2, "0");
    // Include hours only when the exam has at least one hour remaining.
    if (hours > 0) {
      const hh = String(hours).padStart(2, "0");
      return `${hh}:${mm}:${ss}`;
    }
    return `${mm}:${ss}`;
  }

  /**
   * Ask the server to finalize and submit the attempt when time runs out.
   */
  async function autoSubmitOnTimeout() {
    // Prevent duplicate submit calls if multiple callbacks fire near zero.
    if (hasSubmitted) {
      return;
    }
    hasSubmitted = true;

    try {
      // Send a POST request with the CSRF header to finalize the attempt on the server.
      const response = await fetch(submitUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({ reason: "timeout" }),
      });
      // Parse the JSON payload containing the destination result URL.
      const data = await response.json();
      // Navigate to the result page returned by the server.
      if (data.redirect) {
        window.location.href = data.redirect;
      }
    } catch (error) {
      // Reload the page on transient network failure so lazy finalization takes over.
      window.location.reload();
    }
  }

  /**
   * Fetch the authoritative remaining seconds from the server to correct clock drift.
   */
  async function syncWithServer() {
    // Skip syncing if submission is already in flight.
    if (hasSubmitted) {
      return;
    }

    try {
      // Request current remaining seconds via authenticated POST with CSRF header.
      const response = await fetch(timeSyncUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: "{}",
      });
      // Ignore non-OK responses so a momentary glitch does not break the UI.
      if (!response.ok) {
        return;
      }
      // Update our local display counter with the server's authoritative value.
      const data = await response.json();
      if (typeof data.seconds_left === "number") {
        secondsLeft = data.seconds_left;
        // Render the synced time right away.
        if (timerDisplay) {
          timerDisplay.textContent = formatTime(secondsLeft);
        }
        // Trigger immediate submission if the server says time is already up.
        if (secondsLeft <= 0) {
          autoSubmitOnTimeout();
        }
      }
    } catch (error) {
      // Keep counting locally if a single sync request fails.
    }
  }

  // Render the initial countdown value immediately on page load.
  if (timerDisplay) {
    timerDisplay.textContent = formatTime(secondsLeft);
  }

  // If the attempt has already reached zero on load, trigger submission right away.
  if (secondsLeft <= 0) {
    autoSubmitOnTimeout();
    return;
  }

  // Tick the display timer once every second.
  setInterval(function () {
    // Stop decrementing once submission has started.
    if (hasSubmitted) {
      return;
    }
    secondsLeft = Math.max(0, secondsLeft - 1);
    // Update the visible countdown badge.
    if (timerDisplay) {
      timerDisplay.textContent = formatTime(secondsLeft);
    }
    // Automatically submit when the countdown reaches zero.
    if (secondsLeft <= 0) {
      autoSubmitOnTimeout();
    }
  }, 1000);

  // Re-sync with the server every 30 seconds so browser sleep or clock drift cannot skew display.
  setInterval(syncWithServer, 30000);
})();
