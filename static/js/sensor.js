// Draws the chart of one sensor. trust/views.py prepares the numbers.

const sensor = JSON.parse(document.getElementById("sensor-data").textContent);
const LINE = "#257de0";
const SUSPICIOUS = "#dc3c3d";
// Size and colour both differ, so the dots do not depend on colour alone.
const dotSize = sensor.suspicious.map((bad) => (bad ? 4 : 0));

Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
Chart.defaults.color = "#666666";

new Chart(document.getElementById("sensor-chart"), {
  type: "line",
  data: {
    labels: sensor.labels,
    datasets: [
      {
        label: sensor.name,
        data: sensor.values,
        borderColor: LINE,
        borderWidth: 2,
        // A single value has no line, so show it as a dot.
        pointRadius: sensor.values.length === 1 ? 4 : dotSize,
        pointHoverRadius: 5,
        pointBackgroundColor: sensor.suspicious.map((bad) => (bad ? SUSPICIOUS : LINE)),
        pointBorderWidth: 0,
        // The line between two suspicious values is red as well.
        segment: {
          borderColor: (part) =>
            sensor.suspicious[part.p0DataIndex] && sensor.suspicious[part.p1DataIndex]
              ? SUSPICIOUS
              : LINE,
        },
      },
    ],
  },
  options: {
    animation: false,
    maintainAspectRatio: false,
    interaction: { mode: "index", intersect: false },
    scales: {
      x: { grid: { display: false }, ticks: { maxTicksLimit: innerWidth < 768 ? 4 : 8, maxRotation: 0 } },
      y: { grid: { color: "#e7e7e7" }, border: { display: false }, ticks: { maxTicksLimit: 6 } },
    },
    plugins: {
      legend: { display: false },
      tooltip: {
        callbacks: {
          afterLabel: (item) => (sensor.suspicious[item.dataIndex] ? "Suspicious" : ""),
        },
      },
    },
  },
});
