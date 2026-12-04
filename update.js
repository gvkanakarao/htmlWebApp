const BACKEND_URL = "https://stock-tracker-api-7snp.onrender.com";

const form_upload = document.getElementById("syncForm");
const form_download = document.getElementById("downloadForm");

//Load the category table on page load
document.addEventListener("DOMContentLoaded", async () => {
  try {
    const response = await fetch(`${BACKEND_URL}/get-cat-table`);
    if (!response.ok) {
      throw new Error(`HTTP error! status: ${response.status}`);
    }

    const catData = await response.json();
    add_cat_table(catData);
  } catch (err) {
    alert("Failed to load category data: " + err.message);
  }
});

form_upload.addEventListener("submit", async (event) => {
  event.preventDefault(); // Stop browser from navigating away

  const formData = new FormData(form_upload);

  try {
    const response = await fetch(`${BACKEND_URL}/upload-table`, {
      method: "POST",
      body: formData,
    });

    if (!response.ok) {
      throw new Error(`Upload failed (${response.status})`);
    }

    // const result = await response.json();
    //console.log(response);
    const message = await response.text();
    alert(message);

    form_upload.reset(); // Optional: clear selected file/dropdown
  } catch (err) {
    alert("Upload failed: " + err.message);
  }
});

// To download a table
form_download.addEventListener("submit", async (event) => {
  event.preventDefault(); // Stop browser from navigating away
  const fname = document.getElementById("down_tableSelect").value;

  try {
    const response = await fetch(
      `${BACKEND_URL}/download-table?fname=${encodeURIComponent(fname)}`,
    );

    if (!response.ok) {
      throw new Error(`Download failed (${response.status})`);
    }

    // 1. Convert response to a binary Blob instead of JSON
    const blob = await response.blob();

    // 2. Create a temporary link and trigger the download
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${fname}.csv`; // Sets the downloaded filename
    document.body.appendChild(a);
    a.click();

    // 3. Clean up
    a.remove();
    window.URL.revokeObjectURL(url);
    form_download.reset(); // Reset the download form (fixed typo from form_upload)
  } catch (err) {
    alert("Download failed: " + err.message);
  }
});
//To sync data from raw_trades to stock_data
const syncDataBtn = document.getElementById("syncDataBtn");

syncDataBtn.addEventListener("click", async (event) => {
  event.preventDefault();
  console.log("Syncing data from raw_trades to stock_data...");

  try {
    const response = await fetch(`${BACKEND_URL}/sync-raw-table`, {
      method: "POST",
    });

    const text = await response.text();
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${text}`);
    }

    alert(text);
  } catch (err) {
    alert("Sync failed: " + err.message);
  }
});

function add_cat_table(x) {
    const tbody = document.getElementById("catTableBody");
    tbody.innerHTML = x
      .map(
        (row, index) => `
          <tr>
          <td>${row.tx_no ?? index + 1}</td>
          <td>${row["ticker"]}</td>
          <td>${row["category"]}</td>
          <td>${row["y_symbol"]}</td>
        </tr>`,
      )
      .join("");
  }
