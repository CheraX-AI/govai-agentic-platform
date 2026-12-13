"use strict";

const element = (id) => document.getElementById(id);
const input = element("document");
const extractButton = element("extract");
let activeRequest = null;
let previewUrl = null;
let extractedText = "";
let croppedImage = null;
let cropUrl = null;

const errors = {
  size_limit: "Choose a document no larger than 10 MiB.",
  page_limit: "This prototype accepts at most 10 PDF pages.",
  pixel_limit: "This image is too large. Use an image below 12 million pixels.",
  unsupported_type: "Choose a PDF, PNG or JPEG document.",
  encrypted_pdf: "Use a PDF without password protection.",
  invalid_document: "The document could not be read. Check its format and try again.",
  processing_timeout: "Processing took too long. Try a smaller or clearer document.",
  busy: "Another extraction is running. Please wait and try again.",
  processing_failed: "Extraction failed. Try an unlocked PDF or a clear printed image.",
  tool_unavailable: "The local OCR tools are unavailable. Start the review Docker image.",
  output_limit: "The extracted output exceeded this prototype's limit.",
  unsupported_language: "Choose English, Tamil or Tamil + English.",
  unsupported_layout: "Choose one of the available text layouts.",
  unsupported_engine: "Choose Tesseract or PaddleOCR.",
  engine_unavailable: "PaddleOCR is unavailable in this image. Use the PaddleOCR test image.",
};

function clearResults() {
  extractedText = "";
  element("pages").replaceChildren();
  element("warnings").textContent = "";
  element("summary").replaceChildren();
  element("expected").value = "";
  element("comparison-result").textContent = "";
  element("results").hidden = true;
  element("empty").hidden = false;
  element("copy").disabled = true;
}

function clearPreview() {
  clearCrop();
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = null;
  element("preview").removeAttribute("src");
  element("preview").hidden = true;
}

function clearCrop() {
  if (cropUrl) URL.revokeObjectURL(cropUrl);
  cropUrl = null;
  croppedImage = null;
  element("crop-preview").removeAttribute("src");
  element("crop-preview").hidden = true;
  element("use-crop").checked = false;
  element("use-crop").disabled = true;
  element("crop-status").textContent = "";
  for (const [edge, value] of [["left", 0], ["top", 0], ["right", 100], ["bottom", 100]]) {
    element(`crop-${edge}`).value = value;
  }
}

function showCrop(blob) {
  if (cropUrl) URL.revokeObjectURL(cropUrl);
  croppedImage = blob;
  cropUrl = URL.createObjectURL(blob);
  element("crop-preview").src = cropUrl;
  element("crop-preview").hidden = false;
  element("use-crop").disabled = false;
  element("use-crop").checked = false;
  clearResults();
  element("crop-status").textContent = "Check all edges, then select Use this crop to test it.";
  element("status").textContent = "Crop preview ready. Choose the crop or original, then extract.";
}

function cropControlsBusy(busy) {
  element("find-card").disabled = busy;
  element("manual-crop").disabled = busy;
  element("use-crop").disabled = busy || !croppedImage;
}

input.addEventListener("change", () => {
  clearResults();
  clearPreview();
  const file = input.files[0];
  element("card-tools").hidden = !file || !["image/png", "image/jpeg"].includes(file.type);
  extractButton.disabled = !file;
  element("status").textContent = "Ready when you are.";
  element("file-info").textContent = file
    ? `${file.name} · ${(file.size / (1024 * 1024)).toFixed(2)} MiB`
    : "No document selected.";
  if (file && ["image/png", "image/jpeg"].includes(file.type) && file.size <= 10 * 1024 * 1024) {
    previewUrl = URL.createObjectURL(file);
    element("preview").src = previewUrl;
    element("preview").hidden = false;
  }
});

element("find-card").addEventListener("click", async () => {
  const file = input.files[0];
  if (!file || activeRequest) return;
  if (file.size > 10 * 1024 * 1024) {
    element("crop-status").textContent = errors.size_limit;
    return;
  }
  activeRequest = new AbortController();
  input.disabled = true;
  extractButton.disabled = true;
  cropControlsBusy(true);
  clearResults();
  element("crop-status").textContent = "Looking for a card boundary locally…";
  try {
    const response = await fetch("/prepare-card", {
      method: "POST",
      headers: { "Content-Type": file.type, "X-GovAI-Review": "1" },
      body: file,
      signal: activeRequest.signal,
      cache: "no-store",
      credentials: "omit",
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    clearCrop();
    if (result.status === "card_crop_proposed") {
      const bytes = Uint8Array.from(atob(result.image_base64), (value) => value.charCodeAt(0));
      showCrop(new Blob([bytes], { type: "image/png" }));
    } else {
      element("crop-status").textContent = result.status === "multiple_card_candidates"
        ? "Several possible cards found. Adjust the crop manually or use the original."
        : "No clear card boundary found. Adjust the crop manually or use the original.";
    }
  } catch (error) {
    if (error.name !== "AbortError") {
      element("crop-status").textContent = errors[error.message] || "Card detection failed.";
    }
  } finally {
    activeRequest = null;
    input.disabled = false;
    extractButton.disabled = !input.files[0];
    cropControlsBusy(false);
  }
});

element("manual-crop").addEventListener("click", async () => {
  const file = input.files[0];
  if (!file || activeRequest) return;
  const edges = ["left", "top", "right", "bottom"]
    .map((edge) => Number(element(`crop-${edge}`).value));
  const [left, top, right, bottom] = edges;
  if (edges.some((value) => !Number.isFinite(value) || value < 0 || value > 100)
      || right <= left || bottom <= top || file.size > 10 * 1024 * 1024) {
    element("crop-status").textContent = "Use valid edges from 0–100% and a file below 10 MiB.";
    return;
  }

  // Decode the original each time: a second crop must not crop an earlier crop.
  // Bound allocation and close the bitmap; no image or coordinates are persisted.

  const request = new AbortController();
  activeRequest = request;
  input.disabled = true;
  extractButton.disabled = true;
  cropControlsBusy(true);
  let bitmap = null;
  try {
    bitmap = await createImageBitmap(file);
    if (bitmap.width * bitmap.height > 12000000) throw new Error("pixel_limit");
    const x = Math.floor(bitmap.width * left / 100);
    const y = Math.floor(bitmap.height * top / 100);
    const width = Math.max(1, Math.floor(bitmap.width * right / 100) - x);
    const height = Math.max(1, Math.floor(bitmap.height * bottom / 100) - y);
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    canvas.getContext("2d").drawImage(bitmap, x, y, width, height, 0, 0, width, height);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
    if (!request.signal.aborted && blob) showCrop(blob);
  } catch (error) {
    if (!request.signal.aborted) {
      element("crop-status").textContent = errors[error.message] || "Could not crop this image.";
    }
  } finally {
    if (bitmap) bitmap.close();
    activeRequest = null;
    input.disabled = false;
    extractButton.disabled = !input.files[0];
    cropControlsBusy(false);
  }
});

element("use-crop").addEventListener("change", clearResults);

function showResults(result) {
  clearResults();
  extractedText = result.full_text;
  element("results").hidden = false;
  element("empty").hidden = true;
  element("copy").disabled = !extractedText;
  const stats = [
    element("use-crop").checked ? "Cropped image used" : "Original document used",
    result.engine === "paddle" ? "PaddleOCR selected" : "Tesseract selected",
    `${result.pages.length} page${result.pages.length === 1 ? "" : "s"}`,
    `${extractedText.length.toLocaleString()} characters`,
    `${result.elapsed_seconds.toFixed(2)} seconds`,
    "Review required",
  ];
  for (const value of stats) {
    const badge = document.createElement("span");
    badge.textContent = value;
    element("summary").append(badge);
  }
  const messages = {
    ocr_confidence_uncalibrated: "OCR confidence has not been calibrated as field accuracy.",
    blank_page: "A blank page was detected.",
    unreadable_page: "No readable text was found on at least one page.",
    unsupported_language: "The page includes text outside the selected supported language.",
  };
  element("warnings").textContent = result.flags.map((flag) => messages[flag] || flag).join(" ");

  // Uploaded text is untrusted data. Never insert it as HTML or execute links,
  // instructions or scripts that happen to appear in an extracted document.

  for (const page of result.pages) {
    const section = document.createElement("section");
    section.className = "page";
    const title = document.createElement("h3");
    const methods = { native: "Native PDF text", ocr: "Tesseract OCR", paddle: "PaddleOCR" };
    const method = methods[page.method] || "OCR";
    title.textContent = `Page ${page.number} · ${method}`;
    const content = document.createElement("pre");
    content.textContent = page.text || "No readable text found on this page.";
    section.append(title, content);
    element("pages").append(section);
  }
}

extractButton.addEventListener("click", async () => {
  const file = element("use-crop").checked ? croppedImage : input.files[0];
  if (!file || activeRequest) return;
  clearResults();
  if (file.size > 10 * 1024 * 1024) {
    element("status").textContent = errors.size_limit;
    return;
  }
  if (!["application/pdf", "image/png", "image/jpeg"].includes(file.type)) {
    element("status").textContent = errors.unsupported_type;
    return;
  }
  activeRequest = new AbortController();
  cropControlsBusy(true);
  extractButton.disabled = true;
  input.disabled = true;
  element("language").disabled = true;
  element("layout").disabled = true;
  element("engine").disabled = true;
  element("status").textContent = "Extracting locally. Larger scans may take longer…";
  try {
    const response = await fetch("/extract", {
      method: "POST",
      headers: {
        "Content-Type": file.type, "X-GovAI-Review": "1",
        "X-OCR-Language": element("language").value,
        "X-OCR-Layout": element("layout").value,
        "X-OCR-Engine": element("engine").value,
      },
      body: file,
      signal: activeRequest.signal,
      cache: "no-store",
      credentials: "omit",
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    showResults(result);
    element("status").textContent = extractedText
      ? "Extraction finished. Compare the text with the original."
      : "Processing finished, but no readable text was found. Try a clearer image.";
  } catch (error) {
    if (error.name !== "AbortError") {
      element("status").textContent = errors[error.message]
        || "Could not reach the local extraction tool.";
    }
  } finally {
    activeRequest = null;
    cropControlsBusy(false);
    input.disabled = false;
    element("language").disabled = false;
    element("engine").disabled = false;
    element("layout").disabled = element("engine").value === "paddle";
    extractButton.disabled = !input.files[0];
  }
});

element("engine").addEventListener("change", () => {
  clearResults();
  element("layout").disabled = element("engine").value === "paddle";
  element("status").textContent = "Engine changed. Extract again to compare the same document.";
});

element("clear").addEventListener("click", () => {
  if (activeRequest) activeRequest.abort();
  input.value = "";
  clearResults();
  clearPreview();
  extractButton.disabled = true;
  element("card-tools").hidden = true;
  element("file-info").textContent = "No document selected.";
  element("status").textContent = "Document and results cleared from this page.";
});

element("copy").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(extractedText);
    element("status").textContent = "Extracted text copied to your clipboard.";
  } catch {
    element("status").textContent = "Copy was unavailable. Select the text manually.";
  }
});

element("compare").addEventListener("click", () => {
  const normalize = (text) => text.replace(/\s+/g, " ").trim();
  const expected = normalize(element("expected").value);
  element("comparison-result").textContent = !expected
    ? "Paste the manually checked expected text first."
    : expected === normalize(extractedText)
      ? "Exact text match after whitespace normalization. Review other document samples too."
      : "The texts differ. Check the extracted output against the original document.";
});

// Do not retain documents or results in browser storage or telemetry.

window.addEventListener("pagehide", () => {
  if (activeRequest) activeRequest.abort();
  clearResults();
  clearPreview();
  input.value = "";
});
