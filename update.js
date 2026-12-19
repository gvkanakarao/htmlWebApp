const BACKEND_URL = "https://stock-tracker-api-7snp.onrender.com";

const form_upload = document.getElementById("syncForm");
const form_download = document.getElementById("downloadForm");
const syncDataBtn = document.getElementById("syncDataBtn");
const syncLog = document.getElementById("sync_log");
const upload_button = document.getElementById("upload_button");


//Load the category table on page load
const catDetails = document.getElementById("catDetails");
let isCatLoaded = false;

catDetails.addEventListener("toggle", async () => {
  // Only run when opening (not closing) and if not already loaded
  if (catDetails.open && !isCatLoaded) {
    try {
      const response = await fetch(`${BACKEND_URL}/get-cat-table`);
      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`);
      }

      const catData = await response.json();
      add_cat_table(catData);
      isCatLoaded = true; // Mark as loaded
    } catch (err) {
      alert("Failed to load category data: " + err.message);
    }
  }
});

form_upload.addEventListener("submit", async (event) => {
  event.preventDefault(); // Stop browser from navigating away
  upload_button.innerHTML = "Updating....";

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
  upload_button.innerHTML = "Update"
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

syncDataBtn.addEventListener("click", async (event) => {
  event.preventDefault();
  console.log("Syncing data from raw_trades to stock_data...");
  syncLog.innerHTML = "Syncing data...";
  let logHtml = "";

  try {
    const response = await fetch(`${BACKEND_URL}/sync-raw-table`, {
      method: "POST",
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || `HTTP ${response.status}`);
    }
    logHtml = data.message;
    syncLog.innerHTML = logHtml;
  } catch (err) {
    alert("Sync failed : " + err.message);
    syncLog.innerHTML = "Please click the sync button";
    return;
  }


  // // Updating hold table
  // logHtml += "-----updating hold table------- <br>";
  // syncLog.innerHTML = logHtml;

  // try {
  //   const response = await fetch(`${BACKEND_URL}/clear-update-hold-table`, {
  //     method: "POST",
  //   });
  //   const holdData = await response.json();
  //   if (!response.ok) {
  //     throw new Error(
  //       holdData.detail ||
  //         `HTTP error in hold update! status: ${response.status}`,
  //     );
  //   }
  //   logHtml += holdData.message;
  //   logHtml += "-----hold table updated------- <br>";
  //   syncLog.innerHTML = logHtml;
  // } catch (err) {
  //   alert("Hold table update failed: " + err.message);
  // }
});
// UPdate category table
function add_cat_table(x) {
  const tbody = document.getElementById("catTableBody");
  tbody.innerHTML = x
    .map(
      (row, index) => `
        <tr data-ticker="${row.ticker}">
          <td>${row.tx_no ?? index + 1}</td>
          <td>${row.ticker}</td>
          <td>
            <input type="text" class="cat-input" value="${row.category ?? ''}" />
          </td>
          <td>
            <input type="text" class="ysym-input" value="${row.y_symbol ?? ''}" />
          </td>
          <td>
            <button onclick="updateCategoryRow(this)">Save</button>
          </td>
        </tr>`
    )
    .join("");
}

// Saving category data
async function updateCategoryRow(btn) {
  const tr = btn.closest("tr");
  const payload = {
    ticker: tr.dataset.ticker,
    category: tr.querySelector(".cat-input").value.trim(),
    y_symbol: tr.querySelector(".ysym-input").value.trim(),
  };

  btn.disabled = true;
  btn.textContent = "Saving...";

  try {
    fetch(`${BACKEND_URL}/get-cat-table`);
    const res = await fetch(`${BACKEND_URL}/update-category`, {
      method: "POST", 
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (!res.ok) throw new Error("Update failed");
    btn.textContent = "Saved!";
    setTimeout(() => (btn.textContent = "Save"), 1500);
  } catch (err) {
    alert("Error updating " + payload.ticker);
    btn.textContent = "Save";
  } finally {
    btn.disabled = false;
  }
}
//Load the ETF table on page load
const etf_table_id = document.getElementById("etf_table_id");
let isETFLoaded = false;

etf_table_id.addEventListener("toggle", async () => {
  // Only run when opening (not closing) and if not already loaded
  if (etf_table_id.open && !isETFLoaded) {
    try {
      const response = await fetch(`${BACKEND_URL}/get-etf-table`);
      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`);
      }

      const etf_Data = await response.json();
      add_ETF_table(etf_Data);
      isETFLoaded = true; // Mark as loaded
    } catch (err) {
      alert("Failed to load ETF table: " + err.message);
    }
  }
});
//Filling ETF table
function add_ETF_table(x) {
    const tbody = document.getElementById("ETF_TableBody");
    tbody.innerHTML = x
      .map(
        (row, index) => `
          <tr>
          <td>${row["ETF"]}</td>
          <td>${row["NAV"]}</td>
          <td>${row["Price"]}</td>
          <td>${row["Avg_Premium"]}</td>
          <td>${row["Median_Premium"]}</td>
          <td>${row["Latest_Prem"]}</td>
          <td>${row["last_updated"]}</td>
        </tr>`,
      )
      .join("");
  }
