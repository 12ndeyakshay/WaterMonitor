// Draws the dashboard charts. dashboard/services.py prepares the numbers and
// the page passes them on inside <script id="chart-data">.

const MAX_ROWS = 10; // More bars than this are hard to read. The table has all.
const BAR_THICKNESS = 16;

// A series keeps its colour in every chart. The order of the last three was
// chosen so that colour-blind readers can tell neighbours apart.
const COLOURS = {
  count: "#0e3d7e",
  inlet: "#f47230",
  outlet: "#257de0",
  bod_removed: "#00b894",
  cod_removed: "#f2a600",
  tss_removed: "#ee7fac",
  online: "#0aac23",
  offline: "#dc3c3d",
  unscheduled: "#9c9c9c",
  inactive: "#d5d5d5",
};

Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
Chart.defaults.color = "#666666";
Chart.defaults.maintainAspectRatio = false;
if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
  Chart.defaults.animation = false;
}

const formatNumber = (value) => (value === null ? "–" : value.toLocaleString("en-IN"));
// Long names are cut on the axis. The tooltip and table show them in full.
const shorten = (text, limit) =>
  text.length > limit ? `${text.slice(0, limit - 1)}…` : text;

function drawBars(canvas, chart) {
  const stacked = chart.kind === "stacked";
  const labels = chart.labels.slice(0, MAX_ROWS);
  const barsPerRow = stacked ? 1 : chart.series.length;
  // Taller charts for more rows, so the bars never get squeezed.
  canvas.parentElement.style.height =
    `${labels.length * (barsPerRow * (BAR_THICKNESS + 2) + 16) + 80}px`;

  new Chart(canvas, {
    type: "bar",
    data: {
      labels,
      datasets: chart.series.map((series) => ({
        label: series.name,
        data: series.values.slice(0, MAX_ROWS),
        backgroundColor: COLOURS[series.key],
        barThickness: BAR_THICKNESS,
        borderRadius: 4,
        // A thin white gap between the parts of a stacked bar.
        borderColor: "#ffffff",
        borderWidth: stacked ? { right: 2 } : { top: 1, bottom: 1 },
      })),
    },
    options: {
      indexAxis: "y",
      interaction: { mode: "index", axis: "y", intersect: false },
      scales: {
        x: {
          stacked,
          beginAtZero: true,
          ticks: { precision: 0, maxTicksLimit: 7 },
          grid: { color: "#e7e7e7" },
          border: { display: false },
        },
        y: {
          stacked,
          grid: { display: false },
          ticks: {
            autoSkip: false,
            callback(value) {
              return shorten(this.getLabelForValue(value), this.chart.width < 400 ? 14 : 22);
            },
          },
        },
      },
      plugins: legendAndTooltip(chart),
    },
  });
}

function drawLine(canvas, chart) {
  canvas.parentElement.style.height = "280px";
  const [series] = chart.series;
  new Chart(canvas, {
    type: "line",
    data: {
      labels: chart.labels,
      datasets: [
        {
          label: series.name,
          data: series.values,
          borderColor: COLOURS[series.key],
          backgroundColor: `${COLOURS[series.key]}1a`, // 10% strength
          fill: true,
          borderWidth: 2,
          borderJoinStyle: "round",
          // A dot only where the pointer is, or when there is a single day.
          pointRadius: series.values.length === 1 ? 4 : 0,
          pointHoverRadius: 5,
          pointHoverBorderColor: "#ffffff",
          pointHoverBorderWidth: 2,
          pointBackgroundColor: COLOURS[series.key],
        },
      ],
    },
    options: {
      interaction: { mode: "index", intersect: false },
      scales: {
        x: { grid: { display: false }, ticks: { maxTicksLimit: 8, maxRotation: 0 } },
        y: {
          beginAtZero: true,
          ticks: { precision: 0, maxTicksLimit: 6 },
          grid: { color: "#e7e7e7" },
          border: { display: false },
        },
      },
      plugins: legendAndTooltip(chart),
    },
  });
}

function legendAndTooltip(chart) {
  return {
    legend: {
      // One series needs no legend: the title already names it.
      display: chart.series.length > 1,
      position: "top",
      align: "start",
      labels: { boxWidth: 12, boxHeight: 12, borderRadius: 3, useBorderRadius: true },
    },
    tooltip: {
      callbacks: {
        title: (items) => chart.labels[items[0].dataIndex], // The full name
        label: (item) => ` ${item.dataset.label}: ${formatNumber(item.raw)}`,
      },
    },
  };
}

function fillTable(table, chart) {
  const addRow = (parent, cellType, texts) => {
    const row = parent.insertRow();
    texts.forEach((text, index) => {
      const cell = document.createElement(index === 0 ? "th" : cellType);
      cell.textContent = text; // textContent never runs text as HTML.
      cell.scope = cellType === "th" ? "col" : index === 0 ? "row" : "";
      if (index > 0) cell.className = "text-end";
      row.append(cell);
    });
  };
  addRow(table.createTHead(), "th", [
    chart.label_heading,
    ...chart.series.map((series) => series.name),
  ]);
  const body = table.createTBody();
  chart.labels.forEach((label, index) => {
    addRow(body, "td", [
      label,
      ...chart.series.map((series) => formatNumber(series.values[index])),
    ]);
  });
}

JSON.parse(document.getElementById("chart-data").textContent).forEach((chart) => {
  if (!chart.labels.length) return; // The page already shows a message.
  const section = document.getElementById(`chart-${chart.id}`);
  const canvas = section.querySelector("canvas");
  if (chart.kind === "line") {
    drawLine(canvas, chart);
  } else {
    drawBars(canvas, chart);
    if (chart.labels.length > MAX_ROWS) {
      const note = section.querySelector(".chart-limit");
      note.textContent = `Showing ${MAX_ROWS} of ${chart.labels.length}. The table has all of them.`;
      note.hidden = false;
    }
  }
  fillTable(section.querySelector("table"), chart);
});
