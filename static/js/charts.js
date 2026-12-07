/**
 * charts.js
 * Renders the Pass vs Fail doughnut chart and 5-band Score Distribution bar chart
 * on the teacher exam statistics page using Chart.js.
 */

(function () {
  // Locate the JSON payload element rendered safely by Django's json_script filter.
  const dataEl = document.getElementById("stats-chart-data");
  if (!dataEl || typeof window.Chart === "undefined") {
    return;
  }

  // Parse server-computed statistics passed into the template.
  const stats = JSON.parse(dataEl.textContent);

  // Locate the two Chart.js canvas elements.
  const passFailCanvas = document.getElementById("passFailChart");
  const distCanvas = document.getElementById("scoreDistributionChart");

  // Render the Pass vs Fail doughnut chart using ExamGuard's pastel colors.
  if (passFailCanvas) {
    new window.Chart(passFailCanvas, {
      type: "doughnut",
      data: {
        labels: ["Passed", "Failed"],
        datasets: [
          {
            data: [stats.passed, stats.failed],
            backgroundColor: ["#9CD5B4", "#E5A3A3"],
            borderColor: "#FFFFFF",
            borderWidth: 2,
          },
        ],
      },
      options: {
        responsive: true,
        plugins: {
          legend: { position: "bottom" },
        },
      },
    });
  }

  // Render the 5-band Score Distribution bar chart from 0 to total_marks.
  if (distCanvas) {
    new window.Chart(distCanvas, {
      type: "bar",
      data: {
        labels: stats.band_labels,
        datasets: [
          {
            label: "Students",
            data: stats.band_counts,
            backgroundColor: "#8FA8D8",
            borderRadius: 6,
          },
        ],
      },
      options: {
        responsive: true,
        scales: {
          y: {
            beginAtZero: true,
            ticks: { precision: 0 },
          },
        },
        plugins: {
          legend: { display: false },
        },
      },
    });
  }
})();
