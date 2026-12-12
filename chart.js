const BACKEND_URL = "http://127.0.0.1:8000";

const stockSelect = document.getElementById("stockSelect");
const stockOptions = document.getElementById("stockOptions");

const modal = document.getElementById("priceChartModal");
const modalTitle = document.getElementById("chartModalTitle");
const modalStatus = document.getElementById("chartModalStatus");
const closeBtn = document.getElementById("closeChartModal");
const canvas = document.getElementById("priceLineChart");

let etfRows = [];
let priceChart = null;

function openModal() {
  modal.classList.add("is-open");
}

function closeModal() {
  modal.classList.remove("is-open");
}

function populateEtfOptions(rows) {
  stockOptions.innerHTML = "";
  const seen = new Set();

  rows.forEach((item) => {
    const ticker = item.ETF;
    if (!ticker || seen.has(ticker)) return;
    seen.add(ticker);

    const option = document.createElement("option");
    option.value = ticker;
    stockOptions.appendChild(option);
  });
}

async function loadEtfTickers() {
  try {
    const res = await fetch(`${BACKEND_URL}/get-etf-table`);
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const data = await res.json();
    etfRows = Array.isArray(data) ? data : [];
    populateEtfOptions(etfRows);
  } catch (err) {
    console.error("Failed to load ETF tickers:", err);
  }
}

function renderPriceChart(ticker, dates, prices) {
  if (priceChart) {
    priceChart.destroy();
  }

  priceChart = new Chart(canvas.getContext("2d"), {
    type: "line",
    data: {
      labels: dates,
      datasets: [
        {
          label: `${ticker} Price (1Y)`,
          data: prices,
          borderColor: "#58a6ff",
          backgroundColor: "rgba(88, 166, 255, 0.14)",
          borderWidth: 2,
          pointRadius: 0,
          pointHoverRadius: 4,
          fill: true,
          tension: 0.15,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: {
        mode: "index",
        intersect: false,
      },
      plugins: {
        legend: {
          labels: { color: "#c9d1d9" },
        },
      },
      scales: {
        x: {
          ticks: { color: "#8b949e", maxTicksLimit: 10 },
          grid: { color: "rgba(139, 148, 158, 0.14)" },
        },
        y: {
          ticks: { color: "#8b949e" },
          grid: { color: "rgba(139, 148, 158, 0.14)" },
        },
      },
    },
  });
}

async function showOneYearPricePopup(ticker) {
  modalTitle.textContent = `${ticker} — 1-Year Price Chart`;
  modalStatus.textContent = "Loading 1-year price data...";
  openModal();

  try {
    if (!etfRows.length) {
      const res = await fetch(`${BACKEND_URL}/get-etf-table`);
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const data = await res.json();
      etfRows = Array.isArray(data) ? data : [];
      populateEtfOptions(etfRows);
    }

    const row = etfRows.find((item) => item.ETF === ticker);
    if (!row) {
      throw new Error(`No data found for ${ticker}`);
    }

    let points =
      typeof row.one_y_data === "string"
        ? JSON.parse(row.one_y_data)
        : row.one_y_data;
    if (typeof points === "string") {
      points = JSON.parse(points);
    }

    const dates = points.map((pt) => pt.DATE);
    const prices = points.map((pt) => pt.CLOSE);

    renderPriceChart(ticker, dates, prices);
    modalStatus.textContent = `${dates.length} trading points (${dates[0]} to ${dates.at(-1)})`;
  } catch (err) {
    modalStatus.textContent = `Failed to load chart data: ${err.message}`;
  }
}

document.addEventListener("DOMContentLoaded", () => {
  loadEtfTickers();

  if (stockSelect) {
    stockSelect.addEventListener("change", () => {
      const selectedTicker = stockSelect.value.trim();
      if (!selectedTicker) return;
      const matched = etfRows.some((item) => item.ETF === selectedTicker);
      if (matched) {
        showOneYearPricePopup(selectedTicker);
      }
    });
  }
});

modal.addEventListener("click", (event) => {
  if (event.target === modal) {
    closeModal();
  }
});

closeBtn.addEventListener("click", closeModal);

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && modal.classList.contains("is-open")) {
    closeModal();
  }
});
