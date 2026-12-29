/* Progressive enhancements for CampusCare (no build step). */

document.addEventListener("DOMContentLoaded", () => {
  // Mobile menu toggle
  const navToggle = document.querySelector("[data-nav-toggle]");
  const navLinks = document.querySelector("[data-nav-links]");
  if (navToggle && navLinks) {
    navToggle.addEventListener("click", () => {
      const expanded = navToggle.getAttribute("aria-expanded") === "true";
      navToggle.setAttribute("aria-expanded", String(!expanded));
      navLinks.classList.toggle("is-open", !expanded);
    });
  }

  // Password visibility toggles
  document.querySelectorAll("[data-password-toggle]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = btn.getAttribute("data-password-toggle");
      const input = targetId ? document.getElementById(targetId) : null;
      if (!input) return;
      const isPassword = input.type === "password";
      input.type = isPassword ? "text" : "password";
      btn.textContent = isPassword ? "Hide" : "Show";
      btn.setAttribute("aria-pressed", String(isPassword));
    });
  });

  // Form submit loading state (prevents duplicate submissions)
  document.querySelectorAll("form[data-loading-form]").forEach((form) => {
    form.addEventListener("submit", () => {
      const submitBtn = form.querySelector('button[type="submit"]');
      if (!submitBtn || submitBtn.disabled) return;
      submitBtn.disabled = true;
      const loadingLabel = submitBtn.getAttribute("data-loading-text") || "Working...";
      submitBtn.innerHTML = `<span class="spinner" aria-hidden="true"></span><span>${loadingLabel}</span>`;
    });
  });

  // Immediate client feedback for upload size/type (server enforces strictly too)
  const fileInput = document.querySelector('input[type="file"][data-image-upload]');
  const feedbackEl = document.getElementById("upload-client-feedback");
  if (fileInput && feedbackEl) {
    fileInput.addEventListener("change", () => {
      feedbackEl.textContent = "";
      feedbackEl.className = "field-hint";
      const file = fileInput.files && fileInput.files[0];
      if (!file) return;

      const maxBytes = 3 * 1024 * 1024;
      const allowedTypes = ["image/jpeg", "image/png"];
      if (!allowedTypes.includes(file.type)) {
        feedbackEl.textContent = "Unsupported format selected. Please pick a JPG or PNG image.";
        feedbackEl.style.color = "#fecdd3";
        return;
      }
      if (file.size > maxBytes) {
        feedbackEl.textContent = "Selected file is larger than 3 MB and will be rejected.";
        feedbackEl.style.color = "#fecdd3";
        return;
      }
      const mb = (file.size / (1024 * 1024)).toFixed(2);
      feedbackEl.textContent = `Ready to upload (${mb} MB). EXIF metadata will be stripped on save.`;
      feedbackEl.style.color = "#a7f3d0";
    });
  }

  // Live Triage Recommendation preview on complaint/suggestion submission form
  const descInput = document.getElementById("description");
  const typeSelect = document.getElementById("report_type");
  const catSelect = document.getElementById("category");
  const triageHint = document.getElementById("triage-live-recommendation");
  const csrfInput = document.querySelector('form[data-triage-form] input[name="csrf_token"]');

  if (descInput && catSelect && triageHint && csrfInput) {
    let userChangedCat = Boolean(catSelect.value);
    catSelect.addEventListener("change", () => {
      userChangedCat = true;
    });

    let debounceTimer = null;
    const runPreview = () => {
      const text = descInput.value.trim();
      if (text.length < 10) {
        triageHint.hidden = true;
        return;
      }
      fetch("/api/triage/preview", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrfInput.value,
        },
        body: JSON.stringify({
          description: text,
          report_type: typeSelect ? typeSelect.value : "complaint",
        }),
      })
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
          if (!data || !data.ready) {
            triageHint.hidden = true;
            return;
          }
          if (!userChangedCat && data.recommended_category) {
            catSelect.value = data.recommended_category;
          }
          const parts = [
            `Recommendation: Suggested category "${data.recommended_category}" (${data.confidence} confidence).`,
          ];
          if (data.recommended_urgent && data.urgency_reason) {
            parts.push(data.urgency_reason);
          }
          triageHint.textContent = parts.join(" ");
          triageHint.hidden = false;
        })
        .catch(() => { });
    };

    descInput.addEventListener("input", () => {
      clearTimeout(debounceTimer);
      debounceTimer = setTimeout(runPreview, 350);
    });
  }

  // Admin Chart.js initialization (renders from JSON payload if Chart.js CDN is available)
  const chartDataEl = document.getElementById("admin-chart-data");
  if (chartDataEl && typeof window.Chart !== "undefined") {
    try {
      const payload = JSON.parse(chartDataEl.textContent || "{}");
      const textColor = "#cbd5e1";
      const gridColor = "rgba(255, 255, 255, 0.08)";

      const catCanvas = document.getElementById("chart-categories");
      if (catCanvas && payload.categories) {
        new window.Chart(catCanvas, {
          type: "bar",
          data: {
            labels: payload.categories.labels,
            datasets: [
              {
                label: "Reports",
                data: payload.categories.values,
                backgroundColor: "rgba(139, 92, 246, 0.72)",
                borderColor: "#8b5cf6",
                borderWidth: 1,
                borderRadius: 6,
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: {
              x: { ticks: { color: textColor }, grid: { color: gridColor } },
              y: { beginAtZero: true, ticks: { color: textColor, precision: 0 }, grid: { color: gridColor } },
            },
          },
        });
      }

      const priCanvas = document.getElementById("chart-priorities");
      if (priCanvas && payload.priorities) {
        new window.Chart(priCanvas, {
          type: "doughnut",
          data: {
            labels: payload.priorities.labels,
            datasets: [
              {
                data: payload.priorities.values,
                backgroundColor: ["#fb7185", "#fbbf24", "#6366f1", "#22d3ee"],
                borderColor: "#0d0c1e",
                borderWidth: 2,
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
              legend: { position: "bottom", labels: { color: textColor, boxWidth: 12 } },
            },
          },
        });
      }

      const timeCanvas = document.getElementById("chart-timeline");
      if (timeCanvas && payload.timeline) {
        new window.Chart(timeCanvas, {
          type: "line",
          data: {
            labels: payload.timeline.labels,
            datasets: [
              {
                label: "Submissions",
                data: payload.timeline.values,
                borderColor: "#22d3ee",
                backgroundColor: "rgba(34, 211, 238, 0.16)",
                fill: true,
                tension: 0.3,
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: {
              x: { ticks: { color: textColor }, grid: { color: gridColor } },
              y: { beginAtZero: true, ticks: { color: textColor, precision: 0 }, grid: { color: gridColor } },
            },
          },
        });
      }
    } catch (_err) { }
  }

  // Live polling on Admin Report Detail while a robot job is active
  const pollCard = document.querySelector("[data-robot-poll-url]");
  const snapshotEl = document.getElementById("robot-jobs-snapshot");
  if (pollCard && snapshotEl) {
    try {
      const pollUrl = pollCard.getAttribute("data-robot-poll-url");
      const currentSnapshot = JSON.parse(snapshotEl.textContent || "[]");
      const activeStatuses = new Set(["queued", "accepted", "travelling", "in_progress"]);
      const hasActiveJob = currentSnapshot.some((j) => activeStatuses.has(j.status));

      if (pollUrl && hasActiveJob) {
        const snapshotMap = new Map(
          currentSnapshot.map((j) => [j.id, `${j.status}:${j.evidence_count}`])
        );
        const timerId = setInterval(() => {
          fetch(pollUrl, { headers: { Accept: "application/json" } })
            .then((res) => (res.ok ? res.json() : null))
            .then((data) => {
              if (!data || !Array.isArray(data.jobs)) return;
              const changed =
                data.jobs.length !== snapshotMap.size ||
                data.jobs.some((j) => snapshotMap.get(j.id) !== `${j.status}:${j.evidence_count}`);
              if (changed) {
                clearInterval(timerId);
                window.location.reload();
              }
            })
            .catch(() => { });
        }, 1200);
      }
    } catch (_err) { }
  }

  // 3D Animated Wave Grid in Background (matching image-1.png rectangular boxes)
  init3DWaveGrid();

  // 3D Interactive Tilt & Specular Lighting on Rectangular Boxes (Cards, Hero, Tiles)
  init3DCardTilt();

  // GPS Coordinates & Campus Building Auto-fill
  initGpsHelper();

  // 360° Multi-Angle Photo Viewer Tabs & Auto-Rotation
  init360PhotoViewers();
});

/**
 * 3D Wave Grid Canvas in Background of the Rectangular Boxes
 * Renders an undulating 3D perspective wireframe matrix of rectangular boxes.
 */
function init3DWaveGrid() {
  const canvas = document.getElementById("bg-wave-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  let width = 0;
  let height = 0;
  let dpr = 1;

  function resize() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    width = window.innerWidth;
    height = window.innerHeight;
    canvas.width = Math.floor(width * dpr);
    canvas.height = Math.floor(height * dpr);
    canvas.style.width = width + "px";
    canvas.style.height = height + "px";
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  resize();
  window.addEventListener("resize", resize, { passive: true });

  const cols = 36;
  const rows = 24;
  const gridWidth = 1750;
  const gridDepth = 1050;
  const fov = 480;

  // Camera orientation tilted down over the 3D grid
  const camAngle = 0.92; // ~53 degrees
  const cosA = Math.cos(camAngle);
  const sinA = Math.sin(camAngle);

  let time = 0;
  let mouseX = width / 2;
  let mouseY = height / 2;
  let targetMouseX = mouseX;
  let targetMouseY = mouseY;
  let isMouseActive = false;

  window.addEventListener("mousemove", (e) => {
    targetMouseX = e.clientX;
    targetMouseY = e.clientY;
    isMouseActive = true;
  }, { passive: true });

  window.addEventListener("mouseleave", () => {
    isMouseActive = false;
  });

  function getElevation(nx, nz, t) {
    const wave1 = Math.sin(nx * 3.8 + t * 2.2) * Math.cos(nz * 2.8 + t * 1.6) * 44;
    const wave2 = Math.sin((nx + nz) * 2.5 - t * 1.3) * 24;
    const wave3 = Math.cos(nx * 5.2 - nz * 3.4 + t * 2.1) * 16;

    let ripple = 0;
    if (isMouseActive) {
      const normMX = (mouseX / width - 0.5) * 2;
      const normMY = (mouseY / height - 0.5) * 2;
      const dist = Math.hypot(nx - normMX, nz - normMY);
      ripple = Math.exp(-dist * 3.0) * Math.sin(dist * 12 - t * 5.0) * 36;
    }

    return wave1 + wave2 + wave3 + ripple;
  }

  function project(x3d, y3d, z3d) {
    const rotY = y3d * cosA - z3d * sinA;
    const rotZ = y3d * sinA + z3d * cosA + 400;
    if (rotZ <= 10) return null;
    const scale = fov / rotZ;
    const screenX = width / 2 + x3d * scale;
    const screenY = height * 0.50 + rotY * scale;
    return { x: screenX, y: screenY, scale, elevation: y3d };
  }

  let animFrameId = null;

  function render() {
    if (!prefersReduced) {
      time += 0.024;
      mouseX += (targetMouseX - mouseX) * 0.08;
      mouseY += (targetMouseY - mouseY) * 0.08;
    }

    ctx.clearRect(0, 0, width, height);

    // Compute 3D points forming the matrix of rectangular grid boxes
    const points = [];
    for (let r = 0; r <= rows; r++) {
      points[r] = [];
      const nz = r / rows;
      const z3d = (nz - 0.25) * gridDepth;
      const normZ = (nz - 0.5) * 2;

      for (let c = 0; c <= cols; c++) {
        const nx = c / cols;
        const x3d = (nx - 0.5) * gridWidth;
        const normX = (nx - 0.5) * 2;

        const elev = getElevation(normX, normZ, time);
        points[r][c] = project(x3d, -elev, z3d);
      }
    }

    ctx.lineWidth = 1.5;

    // Draw horizontal grid lines of the rectangular boxes
    for (let r = 0; r <= rows; r++) {
      for (let c = 0; c < cols; c++) {
        const p1 = points[r][c];
        const p2 = points[r][c + 1];
        if (!p1 || !p2) continue;

        const avgElev = (p1.elevation + p2.elevation) / 2;
        const normElev = Math.min(1, Math.max(0, (avgElev + 40) / 80));
        const depthAlpha = Math.min(1, Math.max(0.12, p1.scale * 2.0));

        const rColor = Math.round(124 + normElev * (34 - 124));
        const gColor = Math.round(58 + normElev * (211 - 58));
        const bColor = Math.round(237 + normElev * (238 - 237));
        const alpha = (0.16 + normElev * 0.56) * depthAlpha;

        ctx.strokeStyle = `rgba(${rColor}, ${gColor}, ${bColor}, ${alpha.toFixed(3)})`;
        ctx.beginPath();
        ctx.moveTo(p1.x, p1.y);
        ctx.lineTo(p2.x, p2.y);
        ctx.stroke();
      }
    }

    // Draw vertical grid lines of the rectangular boxes
    for (let c = 0; c <= cols; c++) {
      for (let r = 0; r < rows; r++) {
        const p1 = points[r][c];
        const p2 = points[r + 1][c];
        if (!p1 || !p2) continue;

        const avgElev = (p1.elevation + p2.elevation) / 2;
        const normElev = Math.min(1, Math.max(0, (avgElev + 40) / 80));
        const depthAlpha = Math.min(1, Math.max(0.12, p1.scale * 2.0));

        const rColor = Math.round(124 + normElev * (34 - 124));
        const gColor = Math.round(58 + normElev * (211 - 58));
        const bColor = Math.round(237 + normElev * (238 - 237));
        const alpha = (0.14 + normElev * 0.52) * depthAlpha;

        ctx.strokeStyle = `rgba(${rColor}, ${gColor}, ${bColor}, ${alpha.toFixed(3)})`;
        ctx.beginPath();
        ctx.moveTo(p1.x, p1.y);
        ctx.lineTo(p2.x, p2.y);
        ctx.stroke();
      }
    }

    // Draw luminous star nodes at wave crests
    for (let r = 0; r <= rows; r += 2) {
      for (let c = 0; c <= cols; c += 2) {
        const pt = points[r][c];
        if (!pt) continue;
        if (pt.elevation > 14) {
          const intensity = Math.min(1, (pt.elevation - 14) / 32);
          ctx.fillStyle = `rgba(34, 211, 238, ${(intensity * 0.85).toFixed(2)})`;
          ctx.beginPath();
          ctx.arc(pt.x, pt.y, 2.2 * pt.scale, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    }

    if (!prefersReduced) {
      animFrameId = requestAnimationFrame(render);
    }
  }

  render();

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      if (animFrameId) cancelAnimationFrame(animFrameId);
    } else if (!prefersReduced) {
      animFrameId = requestAnimationFrame(render);
    }
  });
}

/**
 * 3D Interactive Tilt & Specular Lighting on Rectangular Boxes
 * Applies perspective transform and dynamic glare tracking to cards and tiles.
 */
function init3DCardTilt() {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

  const targets = document.querySelectorAll(
    ".card, .card-interactive, .hero-card, .building-tile, .stat-card, .report-card"
  );

  targets.forEach((card) => {
    let bounds = null;
    let isHovering = false;
    let rafId = null;
    let targetRotX = 0;
    let targetRotY = 0;
    let currentRotX = 0;
    let currentRotY = 0;

    function onMouseEnter(e) {
      bounds = card.getBoundingClientRect();
      isHovering = true;
      card.classList.add("is-tilting");
      updateTilt(e);
      loop();
    }

    function updateTilt(e) {
      if (!bounds) bounds = card.getBoundingClientRect();
      const mouseX = e.clientX - bounds.left;
      const mouseY = e.clientY - bounds.top;

      card.style.setProperty("--card-mouse-x", `${mouseX.toFixed(1)}px`);
      card.style.setProperty("--card-mouse-y", `${mouseY.toFixed(1)}px`);

      const normX = (mouseX / bounds.width - 0.5) * 2;
      const normY = (mouseY / bounds.height - 0.5) * 2;

      // Max tilt angle: 11 degrees for unmistakable, tangible 3D depth
      const maxTilt = 11.0;
      targetRotX = -normY * maxTilt;
      targetRotY = normX * maxTilt;
    }

    function onMouseMove(e) {
      if (!isHovering) {
        bounds = card.getBoundingClientRect();
        isHovering = true;
        card.classList.add("is-tilting");
        loop();
      }
      updateTilt(e);
    }

    function onMouseLeave() {
      isHovering = false;
      targetRotX = 0;
      targetRotY = 0;
      setTimeout(() => {
        if (!isHovering) card.classList.remove("is-tilting");
      }, 350);
    }

    function loop() {
      currentRotX += (targetRotX - currentRotX) * 0.16;
      currentRotY += (targetRotY - currentRotY) * 0.16;

      if (isHovering || Math.abs(currentRotX) > 0.04 || Math.abs(currentRotY) > 0.04) {
        card.style.transform = `perspective(900px) rotateX(${currentRotX.toFixed(2)}deg) rotateY(${currentRotY.toFixed(2)}deg) scale3d(1.03, 1.03, 1.03) translateY(-6px)`;
        rafId = requestAnimationFrame(loop);
      } else {
        card.style.transform = "";
        if (rafId) cancelAnimationFrame(rafId);
      }
    }

    card.addEventListener("mouseenter", onMouseEnter);
    card.addEventListener("mousemove", onMouseMove);
    card.addEventListener("mouseleave", onMouseLeave);
  });
}

/**
 * GPS Detection & Building Coordinates Auto-fill for Student Complaint Form
 */
function initGpsHelper() {
  const btnDetect = document.getElementById("btn-detect-gps");
  const latInput = document.getElementById("latitude");
  const lonInput = document.getElementById("longitude");
  const accInput = document.getElementById("gps_accuracy");
  const hintEl = document.getElementById("gps-status-hint");
  const buildingSelect = document.getElementById("building");

  if (buildingSelect && latInput && lonInput) {
    let buildingCoords = {};
    try {
      const raw = buildingSelect.getAttribute("data-building-coords");
      if (raw) buildingCoords = JSON.parse(raw);
    } catch (_e) {}

    buildingSelect.addEventListener("change", () => {
      const selected = buildingSelect.value;
      if (buildingCoords[selected]) {
        const [bLat, bLon] = buildingCoords[selected];
        latInput.value = bLat.toFixed(6);
        lonInput.value = bLon.toFixed(6);
        if (accInput && !accInput.value) accInput.value = "3.0";
        if (hintEl) {
          hintEl.textContent = `📍 Assigned coordinates for ${selected} (${bLat.toFixed(6)}, ${bLon.toFixed(6)}).`;
          hintEl.style.color = "#38bdf8";
        }
      }
    });
  }

  if (btnDetect && latInput && lonInput) {
    btnDetect.addEventListener("click", () => {
      if (!navigator.geolocation) {
        if (hintEl) {
          hintEl.textContent = "Geolocation is not supported by your browser. Coordinates will default to campus building.";
          hintEl.style.color = "#fbbf24";
        }
        return;
      }

      btnDetect.disabled = true;
      btnDetect.textContent = "🛰️ Acquiring GPS...";
      if (hintEl) {
        hintEl.textContent = "Requesting device GPS coordinates...";
        hintEl.style.color = "#93c5fd";
      }

      navigator.geolocation.getCurrentPosition(
        (pos) => {
          btnDetect.disabled = false;
          btnDetect.textContent = "📍 Detect My GPS";
          const lat = pos.coords.latitude;
          const lon = pos.coords.longitude;
          const acc = pos.coords.accuracy || 2.5;

          latInput.value = lat.toFixed(6);
          lonInput.value = lon.toFixed(6);
          if (accInput) accInput.value = acc.toFixed(1);

          if (hintEl) {
            hintEl.textContent = `✅ GPS Coordinates acquired: ${lat.toFixed(6)}° N, ${lon.toFixed(6)}° E (±${acc.toFixed(1)}m).`;
            hintEl.style.color = "#4ade80";
          }
        },
        (err) => {
          btnDetect.disabled = false;
          btnDetect.textContent = "📍 Detect My GPS";
          if (hintEl) {
            hintEl.textContent = `GPS permission or signal unavailable (${err.message}). Using campus building default.`;
            hintEl.style.color = "#fbbf24";
          }
        },
        { enableHighAccuracy: true, timeout: 8000, maximumAge: 10000 }
      );
    });
  }
}

/**
 * 360° Multi-Angle Photo Viewer with Angle Tabs and Smooth Spin Mode
 */
function init360PhotoViewers() {
  document.querySelectorAll(".photo-viewer-360").forEach((viewer) => {
    const tabs = viewer.querySelectorAll(".btn-angle-tab");
    const thumbs = viewer.querySelectorAll(".thumb-item-360");
    const rotateBtn = viewer.querySelector(".btn-rotate-360");
    let rotateTimer = null;
    let currentIdx = 0;

    function selectAngle(idx) {
      if (!tabs[idx]) return;
      currentIdx = idx;
      const tab = tabs[idx];
      const jobId = tab.getAttribute("data-job-id");
      const src = tab.getAttribute("data-src");
      const angle = tab.getAttribute("data-angle");
      const caption = tab.getAttribute("data-caption");

      const mainImg = document.getElementById(`viewer-main-img-${jobId}`);
      const badge = document.getElementById(`viewer-badge-${jobId}`);
      const cap = document.getElementById(`viewer-caption-${jobId}`);

      if (mainImg) mainImg.src = src;
      if (badge) badge.textContent = angle;
      if (cap) cap.textContent = caption;

      tabs.forEach((t, i) => {
        if (i === idx) {
          t.classList.add("btn-primary", "is-active");
          t.classList.remove("btn-secondary");
        } else {
          t.classList.remove("btn-primary", "is-active");
          t.classList.add("btn-secondary");
        }
      });

      thumbs.forEach((th, i) => {
        th.style.borderColor = i === idx ? "#38bdf8" : "transparent";
      });
    }

    tabs.forEach((tab, i) => {
      tab.addEventListener("click", () => {
        if (rotateTimer) stopRotate();
        selectAngle(i);
      });
    });

    thumbs.forEach((th, i) => {
      th.addEventListener("click", () => {
        if (rotateTimer) stopRotate();
        selectAngle(i);
      });
    });

    function stopRotate() {
      if (rotateTimer) {
        clearInterval(rotateTimer);
        rotateTimer = null;
        if (rotateBtn) {
          rotateBtn.textContent = "🔄 Auto-Rotate 360°";
          rotateBtn.classList.remove("btn-primary");
          rotateBtn.classList.add("btn-secondary");
        }
      }
    }

    if (rotateBtn && tabs.length > 1) {
      rotateBtn.addEventListener("click", () => {
        if (rotateTimer) {
          stopRotate();
        } else {
          rotateBtn.textContent = "⏹️ Stop Rotation";
          rotateBtn.classList.remove("btn-secondary");
          rotateBtn.classList.add("btn-primary");
          rotateTimer = setInterval(() => {
            const nextIdx = (currentIdx + 1) % tabs.length;
            selectAngle(nextIdx);
          }, 1200);
        }
      });
    }
  });
}
