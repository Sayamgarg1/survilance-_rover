/**
 * ROVER DETECTION SYSTEM - LEAFLET GPS MAP TRACKER
 * Visualizes live rover GPS position, travel trail, and color-coded
 * detection pins with thumbnail popups (Roadmap Section 6).
 */

let map = null;
let roverMarker = null;
let roverTrail = null;
let trailCoords = [];
let detectionMarkers = [];
let isTrailVisible = true;

document.addEventListener("DOMContentLoaded", () => {
    initLeafletMap();
    loadAllDetectionPins();
});

function initLeafletMap() {
    const mapContainer = document.getElementById("leaflet-map");
    if (!mapContainer) return;

    // Default to Indian College Campus coordinates
    const initialLat = 28.545120;
    const initialLon = 77.192610;

    map = L.map("leaflet-map", {
        center: [initialLat, initialLon],
        zoom: 17,
        zoomControl: true
    });

    // Dark-themed OpenStreetMap tiles via CartoDB Dark Matter
    L.tileLayer("https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png", {
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>',
        subdomains: "abcd",
        maxZoom: 20
    }).addTo(map);

    // Rover Icon with directional orientation
    const roverIcon = L.divIcon({
        className: "custom-rover-pin",
        html: `
            <div style="
                width: 32px; height: 32px;
                background: #2563eb;
                border: 3px solid #ffffff;
                border-radius: 50%;
                display: flex; align-items: center; justify-content: center;
                color: #ffffff; font-size: 15px;
                box-shadow: 0 0 14px #3b82f6;
                transition: transform 0.3s ease;
            ">
                <i class="fa-solid fa-robot"></i>
            </div>
        `,
        iconSize: [32, 32],
        iconAnchor: [16, 16]
    });

    roverMarker = L.marker([initialLat, initialLon], { icon: roverIcon, zIndexOffset: 1000 }).addTo(map);
    roverMarker.bindPopup("<strong>Rover 4B Position</strong><br>Real-time Telemetry");

    // Rover historical path polyline
    roverTrail = L.polyline([], {
        color: "#3b82f6",
        weight: 4,
        opacity: 0.8,
        dashArray: "6, 8"
    }).addTo(map);

    // Initial GPS poll
    fetch("/api/telemetry")
    .then(r => r.json())
    .then(data => {
        if (data.telemetry) updateRoverPosition(data.telemetry);
    });
}

function updateRoverPosition(t) {
    if (!map || !roverMarker || !t.latitude || !t.longitude) return;

    const latLng = [t.latitude, t.longitude];
    roverMarker.setLatLng(latLng);

    // Update trail
    trailCoords.push(latLng);
    if (trailCoords.length > 500) trailCoords.shift();
    if (roverTrail && isTrailVisible) {
        roverTrail.setLatLngs(trailCoords);
    }

    // Update overlay HUD
    const elArea = document.getElementById("map-area-name");
    const elLatLon = document.getElementById("map-latlon");
    const elSpeed = document.getElementById("map-speed");
    const elHeading = document.getElementById("map-heading");

    if (elArea) elArea.innerText = t.area_name || "Campus";
    if (elLatLon) elLatLon.innerText = `${t.latitude.toFixed(5)}, ${t.longitude.toFixed(5)}`;
    if (elSpeed) elSpeed.innerText = `${t.speed} km/h`;
    if (elHeading) elHeading.innerText = `${t.heading}°`;
}

function loadAllDetectionPins() {
    fetch("/api/detections?limit=200")
    .then(r => r.json())
    .then(data => {
        const detections = data.detections || [];
        detections.forEach(det => {
            addDetectionPinToMap(det);
        });
    })
    .catch(err => console.error("Error loading map pins:", err));
}

function addDetectionPinToMap(det) {
    if (!map || !det.latitude || !det.longitude) return;

    const cat = det.category || "garbage_object";
    const isFire = (cat === "fire" || det.class_name.toLowerCase().includes("fire"));
    const isBench = det.class_name.toLowerCase().includes("bench");
    const pinColor = isFire ? "#ef4444" : (isBench ? "#06b6d4" : "#f59e0b");

    const pinIcon = L.divIcon({
        className: "custom-detection-pin",
        html: `
            <div style="
                width: 24px; height: 24px;
                background: ${pinColor};
                border: 2px solid #ffffff;
                border-radius: 50%;
                display: flex; align-items: center; justify-content: center;
                color: #ffffff; font-size: 11px;
                box-shadow: 0 2px 8px rgba(0,0,0,0.5);
                cursor: pointer;
            ">
                <i class="fa-solid fa-camera"></i>
            </div>
        `,
        iconSize: [24, 24],
        iconAnchor: [12, 12]
    });

    const marker = L.marker([det.latitude, det.longitude], { icon: pinIcon }).addTo(map);

    // Popup content with image thumbnail and metadata
    const popupContent = `
        <div style="min-width: 180px; font-family: sans-serif;">
            <div style="width: 100%; height: 110px; background: #000; border-radius: 4px; overflow: hidden; margin-bottom: 6px;">
                <img src="${det.annotated_image_path}" style="width: 100%; height: 100%; object-fit: cover;">
            </div>
            <strong style="font-size: 13px; color: #111;">${det.class_name}</strong>
            <span style="font-size: 11px; background: #2563eb; color: #fff; padding: 1px 5px; border-radius: 3px; margin-left: 4px;">${Math.round(det.confidence * 100)}%</span>
            <div style="font-size: 11px; color: #666; margin: 4px 0;">
                <div><i class="fa-solid fa-clock"></i> ${det.timestamp}</div>
                <div><i class="fa-solid fa-location-dot"></i> ${det.area_name || "Campus"}</div>
            </div>
            <button onclick="openCaptureModal(${JSON.stringify(det).replace(/"/g, '&quot;')})" style="
                width: 100%; background: #0f172a; color: #fff; border: none; padding: 4px 8px; border-radius: 4px; cursor: pointer; font-size: 11px; margin-top: 4px;
            ">Inspect Capture</button>
        </div>
    `;

    marker.bindPopup(popupContent);
    detectionMarkers.push(marker);
}

// Callback invoked when SSE announces a new capture
window.onNewCaptureReceived = function(newDet) {
    addDetectionPinToMap(newDet);
};

// Hook into SSE telemetry updates
const origHandleServerEvent = window.handleServerEvent;
window.handleServerEvent = function(event) {
    if (origHandleServerEvent) origHandleServerEvent(event);
    if (event.telemetry) {
        updateRoverPosition(event.telemetry);
    }
};

function centerOnRover() {
    if (!map || !roverMarker) return;
    map.panTo(roverMarker.getLatLng());
}

function fitAllMarkers() {
    if (!map || detectionMarkers.length === 0) return;
    const group = L.featureGroup([roverMarker, ...detectionMarkers]);
    map.fitBounds(group.getBounds().pad(0.15));
}

function toggleTrail() {
    isTrailVisible = !isTrailVisible;
    if (roverTrail) {
        if (isTrailVisible) {
            roverTrail.setLatLngs(trailCoords);
        } else {
            roverTrail.setLatLngs([]);
        }
    }
}
