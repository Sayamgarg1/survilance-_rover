/**
 * ROVER DETECTION SYSTEM - GALLERY JAVASCRIPT
 * Handles filtering by category, date range, search query,
 * photo card rendering, deletion, and comparison modal.
 */

let searchDebounceTimer = null;

document.addEventListener("DOMContentLoaded", () => {
    loadGalleryDetections();
});

function debounceGallerySearch() {
    clearTimeout(searchDebounceTimer);
    searchDebounceTimer = setTimeout(() => {
        loadGalleryDetections();
    }, 350);
}

function loadGalleryDetections() {
    const grid = document.getElementById("gallery-grid");
    const countDisplay = document.getElementById("gallery-count-display");
    const catFilter = document.getElementById("gallery-category-filter").value;
    const dateFilter = document.getElementById("gallery-date-filter").value;
    const searchVal = document.getElementById("gallery-search-input").value.trim();

    let url = `/api/detections?limit=100`;
    if (catFilter && catFilter !== "all") {
        url += `&category=${encodeURIComponent(catFilter)}`;
    }

    const todayStr = new Date().toISOString().split("T")[0];
    if (dateFilter === "today") {
        url += `&date_from=${todayStr}`;
    } else if (dateFilter === "week") {
        const d = new Date();
        d.setDate(d.getDate() - 7);
        url += `&date_from=${d.toISOString().split("T")[0]}`;
    }

    if (searchVal) {
        url += `&search=${encodeURIComponent(searchVal)}`;
    }

    grid.innerHTML = `
        <div class="loading-state" style="grid-column: 1 / -1; text-align: center; padding: 40px;">
            <i class="fa-solid fa-spinner fa-spin fa-2x"></i>
            <p style="margin-top: 10px; color: var(--text-muted);">Fetching detections from database...</p>
        </div>
    `;

    fetch(url)
    .then(r => r.json())
    .then(data => {
        grid.innerHTML = "";
        const detections = data.detections || [];
        if (countDisplay) countDisplay.innerText = data.total;

        if (detections.length === 0) {
            grid.innerHTML = `
                <div class="empty-state" style="grid-column: 1 / -1; text-align: center; padding: 60px 20px;">
                    <i class="fa-solid fa-camera fa-3x" style="color: var(--text-muted); margin-bottom: 14px;"></i>
                    <h3>No detections found</h3>
                    <p style="color: var(--text-muted); margin-top: 6px;">Try adjusting your search filters or test-injecting an object from the Live View page.</p>
                </div>
            `;
            return;
        }

        detections.forEach(det => {
            const card = createGalleryCard(det);
            grid.appendChild(card);
        });
    })
    .catch(err => {
        console.error("Gallery fetch error:", err);
        grid.innerHTML = `<div class="error-state" style="grid-column: 1 / -1; text-align: center; color: #ef4444; padding: 40px;">Failed to load captures.</div>`;
    });
}

function createGalleryCard(det) {
    const card = document.createElement("div");
    card.className = "gallery-card";

    const cat = det.category || "garbage_object";
    const isFire = (cat === "fire" || det.class_name.toLowerCase().includes("fire"));
    const isBench = det.class_name.toLowerCase().includes("bench");
    const catBadgeClass = isFire ? "badge-cat-fire" : (isBench ? "badge-cat-bench" : "badge-cat-garbage");

    card.innerHTML = `
        <div class="gallery-thumb-wrapper" onclick="openCaptureModal(${JSON.stringify(det).replace(/"/g, '&quot;')})">
            <img src="${det.annotated_image_path}" class="gallery-thumb-img" alt="${det.class_name}" loading="lazy">
            <div class="gallery-badges-overlay">
                <span class="badge ${catBadgeClass}">${det.class_name}</span>
                <span class="badge badge-secondary">${Math.round(det.confidence * 100)}%</span>
            </div>
        </div>
        <div class="gallery-card-body">
            <div class="gallery-card-title">${det.class_name}</div>
            <div class="gallery-card-meta">
                <span><i class="fa-solid fa-clock"></i> ${det.timestamp}</span>
                <span><i class="fa-solid fa-location-dot"></i> ${det.area_name || "Campus"}</span>
                <span><i class="fa-solid fa-crosshairs"></i> Sharpness: ${det.sharpness ? det.sharpness.toFixed(1) : "OK"}</span>
            </div>
            <div class="gallery-card-actions">
                <button class="btn btn-sm btn-outline" onclick="openCaptureModal(${JSON.stringify(det).replace(/"/g, '&quot;')})">
                    <i class="fa-solid fa-eye"></i> Inspect
                </button>
                <button class="btn btn-sm btn-outline-danger" onclick="deleteCaptureItem(${det.id})">
                    <i class="fa-solid fa-trash"></i>
                </button>
            </div>
        </div>
    `;
    return card;
}

function deleteCaptureItem(detId) {
    if (!confirm(`Are you sure you want to delete capture #${detId}?`)) return;

    fetch(`/api/detections/${detId}`, { method: "DELETE" })
    .then(r => r.json())
    .then(data => {
        if (data.success) {
            loadGalleryDetections();
        } else {
            alert("Failed to delete detection.");
        }
    })
    .catch(err => console.error("Delete error:", err));
}
