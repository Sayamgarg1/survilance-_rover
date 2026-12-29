/**
 * ROVER DETECTION SYSTEM - CORE CLIENT JS
 * Handles Server-Sent Events (SSE), Siren GPIO control (Pins 10,14,15),
 * Polarity switching, Telemetry HUD, and Web Audio alarms.
 */

// Global State
let currentActiveCapture = null;
let audioContext = null;
let alarmOscillator = null;
let isAudioAlarmPlaying = false;
let currentSpeedPct = 50;
let fireAudioPlayer = null;

document.addEventListener("DOMContentLoaded", () => {
    initAudioPlayer();
    initSSE();
    initKeyboardControls();
    loadRecentCaptures();
});

function initAudioPlayer() {
    try {
        fireAudioPlayer = new Audio("/static/sounds/fire_alert_padded.mp3");
        fireAudioPlayer.loop = true;
        fireAudioPlayer.preload = "auto";
        // Unlock audio on first user click anywhere if browser requires interaction
        document.addEventListener("click", function unlockAudio() {
            if (fireAudioPlayer) {
                fireAudioPlayer.load();
            }
            document.removeEventListener("click", unlockAudio);
        }, { once: true });
    } catch (e) {
        console.warn("Could not init HTML5 audio player:", e);
    }
}

// ==============================================================================
// SERVER-SENT EVENTS (SSE) REAL-TIME LISTENER
// ==============================================================================
function initSSE() {
    if (!window.EventSource) {
        console.warn("EventSource not supported by browser.");
        return;
    }

    const evtSource = new EventSource("/api/stream/events");

    evtSource.onmessage = (e) => {
        try {
            const data = JSON.parse(e.data);
            handleServerEvent(data);
        } catch (err) {
            console.error("SSE parse error:", err);
        }
    };

    evtSource.onerror = () => {
        console.warn("SSE reconnecting...");
    };
}

function handleServerEvent(event) {
    if (event.type === "telemetry_tick" || event.type === "init") {
        if (event.telemetry) updateTelemetryHUD(event.telemetry);
        if (event.siren) updateSirenUI(event.siren);
        if (event.speaker) updateSpeakerUI(event.speaker);
    } 
    else if (event.type === "new_capture") {
        const badge = document.getElementById("nav-captures-badge");
        if (badge) {
            badge.innerText = parseInt(badge.innerText || 0) + 1;
        }

        prependRecentCapture(event.detection);

        // Fire detection triggers Siren & Camera Speaker Voice Loop!
        if (event.siren_alert || event.speaker_alert) {
            triggerEmergencyAlarm("🔥 CRITICAL FIRE DETECTED!", "Camera Speaker speaking 'AAG' in loop. Pi Siren on Pins 10,14 active.");
        }
        if (event.siren_status) {
            updateSirenUI(event.siren_status);
        }
        if (event.speaker_status) {
            updateSpeakerUI(event.speaker_status);
        }

        if (window.onNewCaptureReceived) {
            window.onNewCaptureReceived(event.detection);
        }
    } 
    else if (event.type === "siren_alert" || event.type === "siren_update" || event.type === "siren_test") {
        if (event.siren) {
            updateSirenUI(event.siren);
        }
        if (event.speaker) {
            updateSpeakerUI(event.speaker);
        }
        if (event.siren && event.siren.status === "ACTIVE") {
            triggerEmergencyAlarm("🔥 FIRE SIREN ENGAGED", event.reason || "Fire detection confirmed.");
        } else if (event.siren && (event.siren.status === "MUTED" || event.siren.status === "STANDBY")) {
            stopEmergencyAlarm();
        }
    }
    else if (event.type === "fire_audio_loop_start") {
        if (event.speaker) updateSpeakerUI(event.speaker);
        triggerEmergencyAlarm("🔥 FIRE VOICE ALERT (LOOPING)", event.reason || "Camera integrated speaker speaking 'AAG' in loop.");
    }
    else if (event.type === "fire_audio_loop_stop") {
        if (event.speaker) updateSpeakerUI(event.speaker);
        stopEmergencyAlarm();
    }
    else if (event.type === "speaker_alert" || event.type === "speaker_update" || event.type === "speaker_test") {
        if (event.speaker) updateSpeakerUI(event.speaker);
        if (event.speaker && event.speaker.status === "SPEAKING") {
            triggerEmergencyAlarm("🔥 CAMERA SPEAKER SPEAKING", event.reason || "Looping audio alert on camera.");
        } else if (event.speaker && (event.speaker.status === "STANDBY" || event.speaker.status === "MUTED")) {
            stopEmergencyAlarm();
        }
    }
}

// ==============================================================================
// TELEMETRY HUD UPDATES
// ==============================================================================
function updateTelemetryHUD(t) {
    const elArea = document.getElementById("hud-area-name");
    const elGps = document.getElementById("hud-gps");
    const elSpeed = document.getElementById("hud-speed");
    const elHeading = document.getElementById("hud-heading");

    if (elArea) elArea.innerText = t.area_name || "Campus";
    if (elGps) elGps.innerText = `${t.latitude.toFixed(5)}, ${t.longitude.toFixed(5)}`;
    if (elSpeed) elSpeed.innerText = `${t.speed} km/h`;
    if (elHeading) elHeading.innerText = `${t.heading}°`;

    const elDistFront = document.getElementById("dist-front-val");
    const elBarFront = document.getElementById("dist-front-bar");
    const elDistBack = document.getElementById("dist-back-val");
    const elBarBack = document.getElementById("dist-back-bar");

    if (elDistFront && elBarFront && t.obstacle_front_cm !== undefined) {
        elDistFront.innerHTML = `${t.obstacle_front_cm} <small>cm</small>`;
        const pctFront = Math.min(100, Math.max(10, (t.obstacle_front_cm / 250.0) * 100));
        elBarFront.style.width = `${pctFront}%`;
        elBarFront.className = "distance-bar " + (t.obstacle_front_cm < 40 ? "danger" : t.obstacle_front_cm < 90 ? "warn" : "ok");
    }

    if (elDistBack && elBarBack && t.obstacle_back_cm !== undefined) {
        elDistBack.innerHTML = `${t.obstacle_back_cm} <small>cm</small>`;
        const pctBack = Math.min(100, Math.max(10, (t.obstacle_back_cm / 250.0) * 100));
        elBarBack.style.width = `${pctBack}%`;
        elBarBack.className = "distance-bar " + (t.obstacle_back_cm < 40 ? "danger" : t.obstacle_back_cm < 90 ? "warn" : "ok");
    }

    const elMovement = document.getElementById("rover-movement-badge");
    if (elMovement && t.movement) {
        elMovement.innerText = t.movement;
    }
}

// ==============================================================================
// SIREN RELAY (PINS 10, 14, 15) CONTROL & STATUS UPDATES
// ==============================================================================
function updateSirenUI(s) {
    const banner = document.getElementById("emergency-banner");
    const card = document.getElementById("siren-control-card");
    const statusHeading = document.getElementById("siren-status-heading");
    const statusDesc = document.getElementById("siren-status-desc");
    const modeBadge = document.getElementById("siren-mode-badge");
    const headerPill = document.getElementById("siren-header-pill");
    const headerText = document.getElementById("siren-header-text");

    const pin10Dot = document.getElementById("pin-10-dot");
    const pin10Text = document.getElementById("pin-10-text");
    const pin14Dot = document.getElementById("pin-14-dot");
    const pin14Text = document.getElementById("pin-14-text");
    const pin15Dot = document.getElementById("pin-15-dot");
    const pin15Text = document.getElementById("pin-15-text");

    // Pin indicators
    if (pin10Dot && pin10Text && s.pin_states) {
        const on = s.pin_states["10"] || s.pin_states[10];
        pin10Dot.className = "pin-dot " + (on ? "on" : "off");
        pin10Text.innerText = s.pin_10_level || (on ? "HIGH (3.3V)" : "LOW (0V)");
        pin10Text.style.color = on ? "#ef4444" : "#94a3b8";
    }
    if (pin14Dot && pin14Text && s.pin_states) {
        const on = s.pin_states["14"] || s.pin_states[14];
        pin14Dot.className = "pin-dot " + (on ? "on" : "off");
        pin14Text.innerText = s.pin_14_level || (on ? "HIGH (3.3V)" : "LOW (0V)");
        pin14Text.style.color = on ? "#ef4444" : "#94a3b8";
    }
    if (pin15Dot && pin15Text && s.pin_states) {
        const on = s.pin_states["15"] || s.pin_states[15];
        pin15Dot.className = "pin-dot " + (on ? "on" : "off");
        pin15Text.innerText = s.pin_15_level || (on ? "HIGH (3.3V)" : "LOW (0V)");
        pin15Text.style.color = on ? "#ef4444" : "#94a3b8";
    }

    // Polarity display
    const polBadge = document.getElementById("polarity-badge");
    if (polBadge && s.polarity_label) {
        polBadge.innerText = s.polarity_label;
    }
    const btnHigh = document.getElementById("btn-polarity-high");
    const btnLow = document.getElementById("btn-polarity-low");
    if (btnHigh && btnLow) {
        if (s.active_high) {
            btnHigh.className = "btn btn-sm btn-primary";
            btnLow.className = "btn btn-sm btn-outline";
        } else {
            btnHigh.className = "btn btn-sm btn-outline";
            btnLow.className = "btn btn-sm btn-primary";
        }
    }

    // Status texts & Badges
    if (s.status === "ACTIVE") {
        if (banner) banner.classList.remove("hidden");
        if (card) card.classList.add("active-alert");
        if (statusHeading) statusHeading.innerText = "SIREN ACTIVE [PINS 10,14: ENERGIZED]";
        if (statusDesc) statusDesc.innerText = s.trigger_reason || "Confirmed Fire on camera.";
        if (modeBadge) { modeBadge.className = "badge badge-danger"; modeBadge.innerText = "ACTIVE"; }
        if (headerPill) { headerPill.className = "status-pill status-active"; }
        if (headerText) { headerText.innerText = "SIREN: ACTIVE (10,14)"; }
    } else if (s.status === "MUTED") {
        if (banner) banner.classList.add("hidden");
        if (card) card.classList.remove("active-alert");
        if (statusHeading) statusHeading.innerText = "SIREN MUTED";
        if (statusDesc) statusDesc.innerText = "Pins 10 & 14 de-energized. Alert pending reset.";
        if (modeBadge) { modeBadge.className = "badge badge-warning"; modeBadge.innerText = "MUTED"; }
        if (headerPill) { headerPill.className = "status-pill status-standby"; }
        if (headerText) { headerText.innerText = "SIREN: MUTED (10,14)"; }
        stopEmergencyAlarm();
    } else if (s.status === "TESTING") {
        if (banner) banner.classList.add("hidden");
        if (statusHeading) statusHeading.innerText = "HARDWARE TEST PULSE (2.5s)";
        if (statusDesc) statusDesc.innerText = "Pulsing siren buzzer on GPIO pins 10, 14, 15...";
        if (modeBadge) { modeBadge.className = "badge badge-danger"; modeBadge.innerText = "TESTING"; }
    } else {
        if (banner) banner.classList.add("hidden");
        if (card) card.classList.remove("active-alert");
        if (statusHeading) statusHeading.innerText = "SIREN STANDBY";
        if (statusDesc) statusDesc.innerText = "Raspberry Pi relay pins 10 & 14 are in standby.";
        if (modeBadge) { modeBadge.className = "badge badge-success"; modeBadge.innerText = "STANDBY"; }
        if (headerPill) { headerPill.className = "status-pill status-standby"; }
        if (headerText) { headerText.innerText = "SIREN: STANDBY (10,14)"; }
        stopEmergencyAlarm();
    }
}

function sirenAction(action) {
    fetch(`/api/siren/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" }
    })
    .then(r => r.json())
    .then(data => {
        if (data.siren) updateSirenUI(data.siren);
    })
    .catch(err => console.error("Siren action failed:", err));
}

function setRelayPolarity(activeHigh) {
    fetch("/api/siren/polarity", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ active_high: activeHigh })
    })
    .then(r => r.json())
    .then(data => {
        if (data.siren) updateSirenUI(data.siren);
    })
    .catch(err => console.error("Polarity error:", err));
}

// ==============================================================================
// CAMERA INTEGRATED SPEAKER & AUDIO ALERT CONTROLS
// ==============================================================================

function updateSpeakerUI(spk) {
    if (!spk) return;

    const card = document.getElementById("speaker-control-card");
    const heading = document.getElementById("speaker-status-heading");
    const desc = document.getElementById("speaker-status-desc");
    const modeBadge = document.getElementById("speaker-mode-badge");
    const headerPill = document.getElementById("speaker-header-pill");
    const headerText = document.getElementById("speaker-header-text");
    const liveText = document.getElementById("speaker-live-state-text");
    const closeBtn = document.getElementById("btn-audio-close");
    const bannerCloseBtn = document.getElementById("btn-banner-audio-close");
    const settingsBadge = document.getElementById("settings-speaker-badge");

    const targetNameEl = document.getElementById("speaker-target-name");
    const voiceClipEl = document.getElementById("speaker-voice-clip");
    const volLevelEl = document.getElementById("speaker-vol-level");

    if (targetNameEl && spk.speaker_name) targetNameEl.innerText = spk.speaker_name;
    if (voiceClipEl && spk.audio_alert_clip) voiceClipEl.innerText = spk.audio_alert_clip;
    if (volLevelEl && spk.volume) volLevelEl.innerText = `${spk.volume} (Boosted for Emergency)`;

    if (settingsBadge) {
        settingsBadge.className = "badge " + (spk.status === "SPEAKING" ? "badge-danger" : spk.status === "MUTED" ? "badge-warning" : "badge-success");
        settingsBadge.innerText = spk.status;
    }

    if (spk.status === "SPEAKING") {
        if (card) card.classList.add("active-speaking");
        if (heading) heading.innerHTML = "<span class='pulse-icon'>🔥</span> SPEAKING 'AAG' (IN LOOP)";
        if (desc) desc.innerText = spk.trigger_reason || `Continuous voice alert looping on ${spk.speaker_name || "Bluetooth speaker"}.`;
        if (modeBadge) { modeBadge.className = "badge badge-danger pulse-badge"; modeBadge.innerText = "SPEAKING (LOOP)"; }
        if (headerPill) { headerPill.className = "status-pill status-active"; }
        if (headerText) { headerText.innerText = "SPEAKER: SPEAKING (LOOP)"; }
        if (liveText) { liveText.innerHTML = "<strong style='color:#ef4444;'><i class='fa-brands fa-bluetooth'></i> Active Voice Loop: 'AAG' Streaming to Bluetooth Speaker</strong>"; }
        if (closeBtn) { closeBtn.classList.add("pulse-glow"); closeBtn.disabled = false; }
        if (bannerCloseBtn) { bannerCloseBtn.classList.add("pulse-glow"); }

        // Start client-side voice playback loop
        playVoiceAudioLoop();

    } else if (spk.status === "TESTING") {
        if (card) card.classList.remove("active-speaking");
        if (heading) heading.innerText = "SPEAKER TESTING (3.5s PULSE)";
        if (desc) desc.innerText = `Sending test voice pulse to ${spk.speaker_name || "Bluetooth speaker"}...`;
        if (modeBadge) { modeBadge.className = "badge badge-warning"; modeBadge.innerText = "TESTING"; }
        if (headerPill) { headerPill.className = "status-pill status-standby"; }
        if (headerText) { headerText.innerText = "SPEAKER: TESTING"; }
        if (liveText) { liveText.innerHTML = "<span style='color:#f59e0b;'><i class='fa-solid fa-play'></i> Testing Audio Output on Bluetooth Speaker...</span>"; }
        if (closeBtn) { closeBtn.classList.remove("pulse-glow"); }

    } else if (spk.status === "MUTED") {
        if (card) card.classList.remove("active-speaking");
        if (heading) heading.innerText = "SPEAKER MUTED";
        if (desc) desc.innerText = "Audio loop silenced by user. Standby for next event.";
        if (modeBadge) { modeBadge.className = "badge badge-warning"; modeBadge.innerText = "MUTED"; }
        if (headerPill) { headerPill.className = "status-pill status-standby"; }
        if (headerText) { headerText.innerText = "SPEAKER: MUTED"; }
        if (liveText) { liveText.innerHTML = "<span class='text-muted'><i class='fa-solid fa-volume-xmark'></i> Audio Closed / Muted</span>"; }
        if (closeBtn) { closeBtn.classList.remove("pulse-glow"); }
        stopVoiceAudioLoop();

    } else {
        // STANDBY
        if (card) card.classList.remove("active-speaking");
        if (heading) heading.innerText = "SPEAKER STANDBY";
        if (desc) desc.innerHTML = `Connected to <strong>${spk.speaker_name || "Mini boost 4"}</strong> &bull; Voice alert ready.`;
        if (modeBadge) { modeBadge.className = "badge badge-success"; modeBadge.innerText = "STANDBY"; }
        if (headerPill) { headerPill.className = "status-pill status-standby"; }
        if (headerText) { headerText.innerText = "SPEAKER: READY"; }
        if (liveText) { liveText.innerHTML = "<span class='text-muted'>Silent &bull; Standby for Fire Trigger</span>"; }
        if (closeBtn) { closeBtn.classList.remove("pulse-glow"); }
        stopVoiceAudioLoop();
    }
}

/**
 * Reconnect Bluetooth Speaker Handler.
 */
function reconnectBluetooth() {
    console.log("Reconnecting Bluetooth speaker...");
    const btn = document.getElementById("btn-bt-reconnect");
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = "<i class='fa-solid fa-spinner fa-spin'></i> Connecting...";
    }

    fetch("/api/audio/reconnect", { method: "POST" })
    .then(r => r.json())
    .then(data => {
        if (data.status) {
            updateSpeakerUI(data.status);
        }
        alert(data.success ? `Connected to ${data.speaker_name}!` : `Bluetooth reconnect response: ${data.speaker_name}`);
    })
    .catch(err => {
        console.error("Reconnect error:", err);
        alert("Could not trigger Bluetooth reconnect.");
    })
    .finally(() => {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = "<i class='fa-brands fa-bluetooth-b'></i> Reconnect";
        }
    });
}

/**
 * Upload Custom Voice Sound File Handler.
 */
function uploadCustomVoice() {
    const fileInput = document.getElementById("voice-file-input");
    const statusEl = document.getElementById("upload-voice-status");
    if (!fileInput || !fileInput.files || fileInput.files.length === 0) {
        if (statusEl) {
            statusEl.style.color = "#ef4444";
            statusEl.innerText = "Please select a .wav or .mp3 voice recording file first.";
        }
        return;
    }

    const file = fileInput.files[0];
    const formData = new FormData();
    formData.append("file", file);

    if (statusEl) {
        statusEl.style.color = "#38bdf8";
        statusEl.innerHTML = "<i class='fa-solid fa-spinner fa-spin'></i> Converting and uploading voice alert...";
    }

    fetch("/api/audio/upload", {
        method: "POST",
        body: formData
    })
    .then(r => r.json())
    .then(data => {
        if (data.success) {
            if (statusEl) {
                statusEl.style.color = "#10b981";
                statusEl.innerText = `Uploaded & activated: ${file.name}`;
            }
            if (data.speaker) {
                updateSpeakerUI(data.speaker);
            }
            // Reload HTML5 audio player with new clip
            if (fireAudioPlayer) {
                fireAudioPlayer.src = "/static/sounds/fire_alert_padded.mp3?t=" + new Date().getTime();
                fireAudioPlayer.load();
            }
        } else {
            if (statusEl) {
                statusEl.style.color = "#ef4444";
                statusEl.innerText = data.error || "Upload failed.";
            }
        }
    })
    .catch(err => {
        if (statusEl) {
            statusEl.style.color = "#ef4444";
            statusEl.innerText = "Network error uploading file: " + err;
        }
    });
}

/**
 * Close Audio Alert Button Handler:
 * Immediately stops the voice loop on the integrated camera speaker and in the browser.
 */
function closeAudioAlert() {
    console.log("Audio Close button pressed: stopping camera speaker loop...");
    stopVoiceAudioLoop();
    stopEmergencyAlarm();

    fetch("/api/audio/close", {
        method: "POST",
        headers: { "Content-Type": "application/json" }
    })
    .then(r => r.json())
    .then(data => {
        if (data.speaker) {
            updateSpeakerUI(data.speaker);
        }
    })
    .catch(err => {
        console.error("Close audio failed:", err);
    });
}

/**
 * Test Camera Speaker Button Handler:
 * Plays a 3.5s pulse through the camera integrated speaker.
 */
function testCameraSpeaker() {
    console.log("Testing camera speaker...");
    // Also play locally for operator feedback
    if (fireAudioPlayer) {
        fireAudioPlayer.currentTime = 0;
        fireAudioPlayer.play().catch(e => console.log("Audio play allowed on user action:", e));
        setTimeout(() => {
            if (fireAudioPlayer && !isAudioAlarmPlaying) {
                fireAudioPlayer.pause();
                fireAudioPlayer.currentTime = 0;
            }
        }, 3500);
    }

    fetch("/api/audio/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" }
    })
    .then(r => r.json())
    .then(data => {
        if (data.speaker) {
            updateSpeakerUI(data.speaker);
        }
    })
    .catch(err => {
        console.error("Test speaker error:", err);
    });
}

/**
 * Manually trigger fire audio loop on camera speaker.
 */
function startAudioAlert() {
    fetch("/api/audio/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: "Manual operator trigger" })
    })
    .then(r => r.json())
    .then(data => {
        if (data.speaker) {
            updateSpeakerUI(data.speaker);
        }
    })
    .catch(err => console.error("Start audio error:", err));
}

function playVoiceAudioLoop() {
    if (fireAudioPlayer) {
        fireAudioPlayer.loop = true;
        const playPromise = fireAudioPlayer.play();
        if (playPromise !== undefined) {
            playPromise.catch(err => {
                console.warn("Autoplay was prevented by browser, will play on next click:", err);
            });
        }
    }
}

function stopVoiceAudioLoop() {
    if (fireAudioPlayer) {
        try {
            fireAudioPlayer.pause();
            fireAudioPlayer.currentTime = 0;
        } catch (e) {}
    }
}

// Global button handler aliases
const testSpeakerPulse = testCameraSpeaker;
const testSpeaker = testCameraSpeaker;
const testBluetoothSpeaker = testCameraSpeaker;
const closeAudio = closeAudioAlert;
const stopAudio = closeAudioAlert;
const startAudio = startAudioAlert;
const testSiren = () => sirenAction("test");
const setSirenPolarity = setRelayPolarity;

// ==============================================================================
// EMERGENCY ALARM UI & SOUNDS
// ==============================================================================
function triggerEmergencyAlarm(title, details) {
    const banner = document.getElementById("emergency-banner");
    const bannerTitle = document.getElementById("emergency-title");
    const bannerDetails = document.getElementById("emergency-details");
    if (banner) banner.classList.remove("hidden");
    if (bannerTitle) bannerTitle.innerText = title;
    if (bannerDetails) bannerDetails.innerText = details;

    playVoiceAudioLoop();

    if (isAudioAlarmPlaying) return;
    try {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) return;
        audioContext = new AudioCtx();

        const osc = audioContext.createOscillator();
        const gain = audioContext.createGain();

        osc.type = "sawtooth";
        const now = audioContext.currentTime;
        osc.frequency.setValueAtTime(700, now);
        for (let i = 0; i < 30; i++) {
            osc.frequency.linearRampToValueAtTime(950, now + i * 0.4 + 0.2);
            osc.frequency.linearRampToValueAtTime(650, now + i * 0.4 + 0.4);
        }

        gain.gain.setValueAtTime(0.08, now); // comfortable volume
        osc.connect(gain);
        gain.connect(audioContext.destination);
        osc.start();

        alarmOscillator = osc;
        isAudioAlarmPlaying = true;
    } catch (e) {
        console.warn("Synthesizer autoplay blocked:", e);
    }
}

function stopEmergencyAlarm() {
    stopVoiceAudioLoop();

    if (isAudioAlarmPlaying && alarmOscillator) {
        try {
            alarmOscillator.stop();
            alarmOscillator.disconnect();
            if (audioContext) audioContext.close();
        } catch (e) {}
        alarmOscillator = null;
        isAudioAlarmPlaying = false;
    }

    const banner = document.getElementById("emergency-banner");
    if (banner) banner.classList.add("hidden");
}

// ==============================================================================
// ROVER MOVEMENT CONTROLS
// ==============================================================================
function sendRoverCommand(cmd) {
    const slider = document.getElementById("speed-slider");
    const speed = slider ? parseInt(slider.value) : currentSpeedPct;

    fetch("/api/rover/control", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ command: cmd, speed: speed })
    })
    .then(r => r.json())
    .then(data => {
        const badge = document.getElementById("rover-movement-badge");
        if (badge) badge.innerText = cmd.toUpperCase();
    })
    .catch(err => console.error("Rover command error:", err));
}

function updateSpeedDisplay(val) {
    currentSpeedPct = parseInt(val);
    const disp = document.getElementById("speed-display");
    if (disp) disp.innerText = `${val}%`;
}

function initKeyboardControls() {
    window.addEventListener("keydown", (e) => {
        if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;

        switch (e.key) {
            case "ArrowUp":
            case "w":
            case "W":
                sendRoverCommand("forward");
                e.preventDefault();
                break;
            case "ArrowDown":
            case "s":
            case "S":
                sendRoverCommand("backward");
                e.preventDefault();
                break;
            case "ArrowLeft":
            case "a":
            case "A":
                sendRoverCommand("left");
                e.preventDefault();
                break;
            case "ArrowRight":
            case "d":
            case "D":
                sendRoverCommand("right");
                e.preventDefault();
                break;
            case " ":
                sendRoverCommand("stop");
                e.preventDefault();
                break;
        }
    });
}

// ==============================================================================
// TEST DETECTION INJECTOR (Fire, Bench, Garbage)
// ==============================================================================
function injectTestScenario(scenario) {
    fetch("/api/simulate/detect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ scenario: scenario })
    })
    .then(r => r.json())
    .then(res => {
        console.log(`Injected test scenario: ${scenario}`);
    })
    .catch(err => console.error("Injection error:", err));
}

function triggerCameraReconnect() {
    fetch("/api/camera/reconnect", { method: "POST" })
    .then(r => r.json())
    .then(data => {
        alert("Connecting directly to rtsp://10.174.197.94:5543/live/channel0 with zero-buffer flags...");
    });
}

function toggleFullscreen() {
    const wrapper = document.getElementById("video-wrapper");
    if (!document.fullscreenElement) {
        wrapper.requestFullscreen().catch(err => console.warn(err));
    } else {
        document.exitFullscreen();
    }
}

// ==============================================================================
// RECENT CAPTURES REEL & MODAL INSPECTOR
// ==============================================================================
function loadRecentCaptures() {
    const reel = document.getElementById("recent-captures-reel");
    if (!reel) return;

    fetch("/api/detections?limit=6")
    .then(r => r.json())
    .then(data => {
        reel.innerHTML = "";
        if (!data.detections || data.detections.length === 0) {
            reel.innerHTML = '<div class="empty-state-mini text-muted"><p>No captures recorded yet. Move rover or click a test button!</p></div>';
            return;
        }

        const badge = document.getElementById("nav-captures-badge");
        if (badge) badge.innerText = data.total;

        data.detections.forEach(det => {
            const card = createReelItem(det);
            reel.appendChild(card);
        });
    })
    .catch(err => console.error("Error loading recent captures:", err));
}

function prependRecentCapture(det) {
    const reel = document.getElementById("recent-captures-reel");
    if (!reel) return;

    const empty = reel.querySelector(".empty-state-mini");
    if (empty) empty.remove();

    const card = createReelItem(det);
    reel.insertBefore(card, reel.firstChild);

    while (reel.children.length > 6) {
        reel.removeChild(reel.lastChild);
    }
}

function createReelItem(det) {
    const div = document.createElement("div");
    div.className = "capture-reel-item";
    div.onclick = () => openCaptureModal(det);

    const cat = det.category || "garbage_object";
    const catClass = (cat === "fire" || det.class_name.toLowerCase().includes("fire")) ? "badge-cat-fire" :
                     det.class_name.toLowerCase().includes("bench") ? "badge-cat-bench" : "badge-cat-garbage";

    div.innerHTML = `
        <div class="reel-thumb-wrapper">
            <img src="${det.annotated_image_path}" class="reel-thumb-img" alt="${det.class_name}" loading="lazy">
            <span class="reel-badge ${catClass}">${Math.round(det.confidence * 100)}%</span>
        </div>
        <div class="reel-meta">
            <div class="reel-class">${det.class_name}</div>
            <div class="reel-time">${det.timestamp.split(" ")[1] || det.timestamp} &bull; ${det.area_name || "Campus"}</div>
        </div>
    `;
    return div;
}

// Lightbox Modal functions
function openCaptureModal(det) {
    currentActiveCapture = det;
    const modal = document.getElementById("capture-modal");
    if (!modal) return;

    document.getElementById("modal-class-title").innerText = `${det.class_name} Detection (#${det.id})`;
    document.getElementById("modal-meta-class").innerText = det.class_name;
    document.getElementById("modal-meta-conf").innerText = `${Math.round(det.confidence * 100)}%`;
    document.getElementById("modal-meta-time").innerText = det.timestamp;
    document.getElementById("modal-meta-location").innerText = `${det.area_name || "Campus"} (${det.latitude ? det.latitude.toFixed(5) : "-"}, ${det.longitude ? det.longitude.toFixed(5) : "-"})`;

    const elModel = document.getElementById("modal-meta-model");
    if (elModel) {
        elModel.innerText = (det.category === "fire" || det.class_name.toLowerCase().includes("fire")) ?
                            "Fire Model (Raspberry Pi Siren Pins 10,14)" : "Model 1: Garbage & Benches";
    }

    const elSharp = document.getElementById("modal-meta-sharpness");
    if (elSharp) {
        elSharp.innerText = det.sharpness ? `${det.sharpness.toFixed(1)} (Laplacian)` : "Good";
    }

    switchModalImage("annotated");

    const dlBtn = document.getElementById("modal-download-btn");
    if (dlBtn) dlBtn.href = det.annotated_image_path;

    modal.classList.remove("hidden");
}

function switchModalImage(mode) {
    if (!currentActiveCapture) return;
    const img = document.getElementById("modal-display-img");
    const btnAnn = document.getElementById("toggle-annotated");
    const btnRaw = document.getElementById("toggle-raw");

    if (mode === "raw") {
        img.src = currentActiveCapture.raw_image_path;
        if (btnRaw) btnRaw.classList.add("active");
        if (btnAnn) btnAnn.classList.remove("active");
    } else {
        img.src = currentActiveCapture.annotated_image_path;
        if (btnAnn) btnAnn.classList.add("active");
        if (btnRaw) btnRaw.classList.remove("active");
    }
}

function closeCaptureModal() {
    const modal = document.getElementById("capture-modal");
    if (modal) modal.classList.add("hidden");
    currentActiveCapture = null;
}
