const BACKEND_URL = "https://stock-tracker-api-7snp.onrender.com";
const form_upload = document.getElementById("syncForm");
const form_download = document.getElementById("downloadForm");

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
