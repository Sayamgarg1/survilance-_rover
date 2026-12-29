// SmartElex Tire & Vision Controller Client Logic
document.addEventListener('DOMContentLoaded', () => {
  // DOM Elements - Top Bar & Arduino
  const statusBadge = document.getElementById('statusBadge');
  const statusText = document.getElementById('statusText');
  const cameraStatusBadge = document.getElementById('cameraStatusBadge');
  const cameraStatusText = document.getElementById('cameraStatusText');

  // DOM Elements - Camera
  const cameraFeed = document.getElementById('cameraFeed');
  const cameraOffline = document.getElementById('cameraOffline');
  const cameraOfflineText = document.getElementById('cameraOfflineText');
  const hudChannelPill = document.getElementById('hudChannelPill');
  const hudLatencyPill = document.getElementById('hudLatencyPill');
  const hudResolution = document.getElementById('hudResolution');
  const hudFps = document.getElementById('hudFps');
  const hudMotionBadge = document.getElementById('hudMotionBadge');
  const hudSirenBadge = document.getElementById('hudSirenBadge');
  const hudProximityBadge = document.getElementById('hudProximityBadge');
  const hudDistanceText = document.getElementById('hudDistanceText');
  const btnModeSnapshot = document.getElementById('btnModeSnapshot');
  const btnModeStream = document.getElementById('btnModeStream');
  const btnToggleChannel = document.getElementById('btnToggleChannel');
  const btnSnapPhoto = document.getElementById('btnSnapPhoto');
  const btnFullscreenCam = document.getElementById('btnFullscreenCam');
  const cameraViewport = document.getElementById('cameraViewport');

  // DOM Elements - Telemetry & Speed
  const speedSlider = document.getElementById('speedSlider');
  const speedDisplay = document.getElementById('speedDisplay');
  const speedPercent = document.getElementById('speedPercent');
  const presetButtons = document.querySelectorAll('.preset-btn[data-speed]');
  const steerSelect = document.getElementById('steerSelect');
  const currentSteerBadge = document.getElementById('currentSteerBadge');
  const balanceSlider = document.getElementById('balanceSlider');
  const currentBalanceBadge = document.getElementById('currentBalanceBadge');
  const balanceValueDisplay = document.getElementById('balanceValueDisplay');
  const balancePresetButtons = document.querySelectorAll('.balance-preset');
  const btnInvertDir = document.getElementById('btnInvertDir');
  const btnTestDrive = document.getElementById('btnTestDrive');
  const hudPort = document.getElementById('hudPort');
  const hudState = document.getElementById('hudState');
  const hudUltra = document.getElementById('hudUltra');
  const logScreen = document.getElementById('logScreen');
  const btnClearLog = document.getElementById('btnClearLog');

  // DOM Elements - Ultrasonic Sensor
  const ultraAlertPill = document.getElementById('ultraAlertPill');
  const ultraDistCm = document.getElementById('ultraDistCm');
  const ultraDistIn = document.getElementById('ultraDistIn');
  const proximityBar = document.getElementById('proximityBar');
  const autoStopToggle = document.getElementById('autoStopToggle');

  // DOM Elements - Siren Relay
  const sirenCard = document.getElementById('sirenCard');
  const sirenStatusPill = document.getElementById('sirenStatusPill');
  const btnSirenPulse = document.getElementById('btnSirenPulse');
  const btnSirenOn = document.getElementById('btnSirenOn');
  const btnSirenOff = document.getElementById('btnSirenOff');
  const btnSirenPolarity = document.getElementById('btnSirenPolarity');
  const sirenPolarityText = document.getElementById('sirenPolarityText');

  // DOM Elements - Motion Controls
  const holdModeToggle = document.getElementById('holdModeToggle');
  const dirButtons = {
    'F': document.getElementById('btnForward'),
    'B': document.getElementById('btnBackward'),
    'L': document.getElementById('btnLeft'),
    'R': document.getElementById('btnRight'),
    'S': document.getElementById('btnStop')
  };

  // State Variables
  let currentSpeed = parseInt(speedSlider.value, 10);
  let activeCommand = 'S';
  let continuousDrivingTimer = null;
  let heartbeatTimer = null;
  let hardwarePollTimer = null;

  // Camera State
  let isImageMode = true;
  let currentChannel = 'channel0';
  let imageLoopActive = true;
  let currentBlobUrl = null;
  let isFetchingFrame = false;
  let frameCount = 0;
  let lastFpsCalcTime = performance.now();
  let measuredFps = 0;

  // Siren / Buzzer State
  let sirenActiveHigh = true;
  let sirenIsOn = false;
  let sirenPulsing = false;
  let sirenProximityAlert = false;

  // Ultrasonic State
  let latestDistanceCm = null;

  // ==========================================================================
  // LOGGING UTILITY
  // ==========================================================================
  function appendLog(msg, type = 'ack') {
    const entry = document.createElement('div');
    entry.className = `log-entry ${type}`;
    const timestamp = new Date().toLocaleTimeString();
    entry.textContent = `[${timestamp}] ${msg}`;
    logScreen.appendChild(entry);
    logScreen.scrollTop = logScreen.scrollHeight;

    while (logScreen.children.length > 60) {
      logScreen.removeChild(logScreen.firstChild);
    }
  }

  btnClearLog.addEventListener('click', () => {
    logScreen.innerHTML = '';
  });

  // ==========================================================================
  // ZERO-LAG CAMERA ENGINE (Decoupled Image Loop & Stream)
  // ==========================================================================
  async function fetchNextFrame() {
    if (!imageLoopActive || !isImageMode || isFetchingFrame) return;
    isFetchingFrame = true;

    const t0 = performance.now();
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 1200);

    try {
      const res = await fetch(`/api/camera/snapshot?t=${Date.now()}`, {
        signal: controller.signal,
        cache: 'no-store'
      });
      clearTimeout(timeoutId);

      if (res.ok) {
        const blob = await res.blob();
        const newBlobUrl = URL.createObjectURL(blob);

        cameraFeed.src = newBlobUrl;
        cameraOffline.classList.remove('active');

        if (currentBlobUrl) {
          URL.revokeObjectURL(currentBlobUrl);
        }
        currentBlobUrl = newBlobUrl;

        const latencyMs = Math.round(performance.now() - t0);
        hudLatencyPill.textContent = `${latencyMs} ms`;

        frameCount++;
        const elapsed = performance.now() - lastFpsCalcTime;
        if (elapsed >= 1000) {
          measuredFps = Math.round((frameCount * 1000) / elapsed * 10) / 10;
          hudFps.textContent = `${measuredFps} FPS`;
          frameCount = 0;
          lastFpsCalcTime = performance.now();
        }

        isFetchingFrame = false;
        if (imageLoopActive && isImageMode) {
          requestAnimationFrame(fetchNextFrame);
        }
      } else {
        isFetchingFrame = false;
        setTimeout(fetchNextFrame, 350);
      }
    } catch (err) {
      clearTimeout(timeoutId);
      isFetchingFrame = false;
      cameraOffline.classList.add('active');
      cameraOfflineText.textContent = 'Camera connecting / reconnecting...';
      setTimeout(fetchNextFrame, 1000);
    }
  }

  function setCameraMode(mode) {
    if (mode === 'snapshot') {
      isImageMode = true;
      imageLoopActive = true;
      btnModeSnapshot.classList.add('active');
      btnModeStream.classList.remove('active');
      hudLatencyPill.style.display = 'inline-block';
      appendLog('Camera set to Zero-Lag Image Mode (Zero buffering)', 'sys');
      fetchNextFrame();
    } else {
      isImageMode = false;
      imageLoopActive = false;
      btnModeSnapshot.classList.remove('active');
      btnModeStream.classList.add('active');
      hudLatencyPill.style.display = 'none';
      if (currentBlobUrl) {
        URL.revokeObjectURL(currentBlobUrl);
        currentBlobUrl = null;
      }
      cameraFeed.src = `/api/camera/stream?t=${Date.now()}`;
      appendLog('Camera set to Continuous MJPEG Stream Mode', 'sys');
    }
  }

  btnModeSnapshot.addEventListener('click', () => setCameraMode('snapshot'));
  btnModeStream.addEventListener('click', () => setCameraMode('stream'));

  // Channel Toggle
  async function toggleCameraChannel() {
    const targetChannel = currentChannel === 'channel0' ? 'channel1' : 'channel0';
    appendLog(`Switching Camera to ${targetChannel.toUpperCase()}...`, 'sys');

    try {
      const res = await fetch('/api/camera/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ channel: targetChannel })
      });
      if (res.ok) {
        const data = await res.json();
        currentChannel = targetChannel;
        updateCameraHUD(data.status);
      }
    } catch (e) {
      appendLog(`Failed to switch channel: ${e.message}`, 'err');
    }
  }

  btnToggleChannel.addEventListener('click', toggleCameraChannel);

  // Snapshot Photo Download
  btnSnapPhoto.addEventListener('click', () => {
    const a = document.createElement('a');
    a.href = `/api/camera/snapshot?t=${Date.now()}`;
    a.download = `rover_snap_${Date.now()}.jpg`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    appendLog('Saved high-resolution snapshot to disk', 'ack');
  });

  // Fullscreen Mode
  btnFullscreenCam.addEventListener('click', () => {
    if (!document.fullscreenElement) {
      cameraViewport.requestFullscreen().catch(() => {});
    } else {
      document.exitFullscreen().catch(() => {});
    }
  });

  function updateCameraHUD(camStatus) {
    if (!camStatus) return;
    if (camStatus.connected) {
      cameraStatusBadge.classList.add('connected');
      cameraStatusText.textContent = 'CAM: ONLINE (RTSP)';
      cameraOffline.classList.remove('active');
    } else {
      cameraStatusBadge.classList.remove('connected');
      cameraStatusText.textContent = 'CAM: CONNECTING...';
    }

    currentChannel = camStatus.channel || currentChannel;
    if (currentChannel === 'channel0') {
      hudChannelPill.textContent = 'CHANNEL 0 (2K HD)';
      hudChannelPill.style.borderColor = 'var(--accent-cyan)';
      hudChannelPill.style.color = 'var(--accent-cyan)';
      btnToggleChannel.textContent = '⇄ Switch to Fast CH1';
    } else {
      hudChannelPill.textContent = 'CHANNEL 1 (FAST 60FPS)';
      hudChannelPill.style.borderColor = 'var(--accent-green)';
      hudChannelPill.style.color = 'var(--accent-green)';
      btnToggleChannel.textContent = '⇄ Switch to HD CH0';
    }

    if (camStatus.width && camStatus.height) {
      hudResolution.textContent = `${camStatus.width}x${camStatus.height}`;
    }
    if (camStatus.fps !== undefined && !isImageMode) {
      hudFps.textContent = `${camStatus.fps} FPS`;
    }
  }

  // ==========================================================================
  // SIREN HARDWARE RELAY CONTROLS (Pins 10, 14, 15)
  // ==========================================================================
  async function triggerSirenPulse(duration = 2.5) {
    appendLog(`Triggering Siren Pulse (${duration}s)...`, 'sys');
    setSirenVisual(true, true);

    try {
      const res = await fetch('/api/siren/pulse', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ duration })
      });
      if (res.ok) {
        appendLog('Siren pulse active!', 'ack');
      }
    } catch (e) {
      appendLog(`Siren error: ${e.message}`, 'err');
    }
  }

  async function setSirenState(state) {
    appendLog(`Turning Siren ${state ? 'ON' : 'OFF'}...`, 'sys');
    try {
      const res = await fetch('/api/siren/set', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ state })
      });
      if (res.ok) {
        const data = await res.json();
        updateSirenHUD(data.status);
      }
    } catch (e) {
      appendLog(`Siren set error: ${e.message}`, 'err');
    }
  }

  async function toggleSirenPolarity() {
    const targetPolarity = !sirenActiveHigh;
    appendLog(`Setting Relay to ${targetPolarity ? 'Active-HIGH (3.3V)' : 'Active-LOW (0V Blue Relay)'}...`, 'sys');
    try {
      const res = await fetch('/api/siren/polarity', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ active_high: targetPolarity })
      });
      if (res.ok) {
        const data = await res.json();
        updateSirenHUD(data.status);
      }
    } catch (e) {
      appendLog(`Polarity error: ${e.message}`, 'err');
    }
  }

  btnSirenPulse.addEventListener('click', () => triggerSirenPulse(2.5));
  btnSirenOn.addEventListener('click', () => setSirenState(true));
  btnSirenOff.addEventListener('click', () => setSirenState(false));
  btnSirenPolarity.addEventListener('click', toggleSirenPolarity);

  function setSirenVisual(isOn, isPulsing, isProximity) {
    sirenIsOn = isOn;
    sirenPulsing = isPulsing;
    sirenProximityAlert = isProximity;

    if (isOn || isPulsing) {
      sirenCard.classList.add('active');
      sirenStatusPill.className = 'siren-status-pill blaring';
      sirenStatusPill.textContent = '🚨 MANUAL SIREN ON';
      hudSirenBadge.style.display = 'inline-block';
      hudSirenBadge.textContent = '🚨 SIREN';
    } else if (isProximity) {
      sirenCard.classList.add('active');
      sirenStatusPill.className = 'siren-status-pill blaring';
      sirenStatusPill.textContent = '⚠️ PROXIMITY BEEP (<30cm)';
      hudSirenBadge.style.display = 'inline-block';
      hudSirenBadge.textContent = '⚠️ BEEP (<30cm)';
    } else {
      sirenCard.classList.remove('active');
      sirenStatusPill.className = 'siren-status-pill off';
      sirenStatusPill.textContent = 'BUZZER SILENT (OFF)';
      hudSirenBadge.style.display = 'none';
    }
  }

  function updateSirenHUD(sirenStatus) {
    if (!sirenStatus) return;
    sirenActiveHigh = sirenStatus.active_high;
    sirenPolarityText.textContent = sirenActiveHigh ? 'Active-HIGH (3.3V)' : 'Active-LOW (0V)';
    setSirenVisual(sirenStatus.is_on, sirenStatus.pulsing, sirenStatus.proximity_alert);
  }

  // ==========================================================================
  // ULTRASONIC SENSOR TELEMETRY & OBSTACLE AUTO-BRAKE
  // ==========================================================================
  function updateUltrasonicHUD(ultra) {
    if (!ultra) return;

    if (ultra.detected && ultra.distance_cm !== null) {
      latestDistanceCm = ultra.distance_cm;
      ultraDistCm.textContent = ultra.distance_cm >= 300 ? '>300' : ultra.distance_cm;
      ultraDistIn.textContent = ultra.distance_in >= 118 ? '>118' : ultra.distance_in;
      hudUltra.textContent = `${ultra.distance_cm} cm`;
      hudDistanceText.textContent = `RADAR: ${ultra.distance_cm} cm`;

      // Proximity Bar calculation
      const pct = Math.max(5, Math.min(100, (ultra.distance_cm / 200) * 100));
      proximityBar.style.width = `${pct}%`;

      if (ultra.alert === 'CRITICAL' || ultra.distance_cm <= 30.0) {
        ultraAlertPill.className = 'alert-pill critical';
        ultraAlertPill.textContent = 'CRITICAL OBSTACLE (<30cm)';
        ultraDistCm.style.color = 'var(--accent-red)';
        hudProximityBadge.className = 'hud-proximity-badge critical';

        // Obstacle Auto-Brake Protection
        if (autoStopToggle.checked && activeCommand === 'F') {
          appendLog(`[SAFETY AUTO-BRAKE] Obstacle detected at ${ultra.distance_cm} cm (<30cm)! Halting motors!`, 'err');
          stopMotion();
        }
      } else if (ultra.alert === 'WARNING' || ultra.distance_cm <= 60.0) {
        ultraAlertPill.className = 'alert-pill warning';
        ultraAlertPill.textContent = 'CAUTION OBSTACLE';
        ultraDistCm.style.color = 'var(--accent-yellow)';
        hudProximityBadge.className = 'hud-proximity-badge warning';
      } else {
        ultraAlertPill.className = 'alert-pill clear';
        ultraAlertPill.textContent = 'PATH CLEAR';
        ultraDistCm.style.color = 'var(--accent-green)';
        hudProximityBadge.className = 'hud-proximity-badge';
      }
    } else {
      latestDistanceCm = null;
      ultraDistCm.textContent = '--';
      ultraDistIn.textContent = '--';
      hudUltra.textContent = '-- cm';
      hudDistanceText.textContent = 'RADAR: OFF';
      ultraAlertPill.className = 'alert-pill disconnected';
      ultraAlertPill.textContent = 'SENSOR STANDBY';
      proximityBar.style.width = '100%';
      hudProximityBadge.className = 'hud-proximity-badge';
    }
  }

  // ==========================================================================
  // ARDUINO MOTION COMMANDS & API
  // ==========================================================================
  async function sendCommand(cmd, speed = null) {
    try {
      const payload = { cmd };
      if (speed !== null) payload.speed = speed;

      const res = await fetch('/api/cmd', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });

      if (!res.ok) throw new Error(`HTTP ${res.status}`);

      const data = await res.json();
      if (data.success) {
        appendLog(`ACK: ${data.ack}`, 'ack');
        updateArduinoHUD(data.status);
      } else {
        appendLog(`ERR: ${data.error}`, 'err');
      }
    } catch (err) {
      appendLog(`COMM ERROR: ${err.message}`, 'err');
      updateConnectionStatus(false);
    }
  }

  function updateArduinoHUD(status) {
    if (!status) return;
    updateConnectionStatus(status.connected);
    hudPort.textContent = status.port || '/dev/ttyUSB0';

    if (status.steer) {
      const labels = { 1: '1 TIRE', 2: 'DIFF SPIN', 3: 'PIVOT' };
      currentSteerBadge.textContent = labels[status.steer] || `MODE ${status.steer}`;
      if (document.activeElement !== steerSelect) {
        steerSelect.value = status.steer;
      }
    }

    if (status.balance !== undefined) {
      const b = status.balance;
      let label = '';
      if (b === 0) {
        label = '0% (EQUAL)';
      } else if (b > 0) {
        label = `+${b}% RIGHT BOOST`;
      } else {
        label = `${b}% LEFT BOOST`;
      }
      if (currentBalanceBadge) currentBalanceBadge.textContent = label;
      if (balanceValueDisplay) balanceValueDisplay.textContent = label;
      if (balanceSlider && document.activeElement !== balanceSlider) {
        balanceSlider.value = b;
      }
      if (balancePresetButtons) {
        balancePresetButtons.forEach(btn => {
          btn.classList.toggle('active', parseInt(btn.dataset.balance, 10) === b);
        });
      }
    }

    if (status.inverted !== undefined) {
      btnInvertDir.style.borderColor = status.inverted ? 'var(--accent-cyan)' : 'var(--panel-border)';
      btnInvertDir.style.color = status.inverted ? 'var(--accent-cyan)' : 'var(--text-main)';
    }

    const dirNames = { 'F': 'FORWARD', 'B': 'BACKWARD', 'L': 'LEFT', 'R': 'RIGHT', 'S': 'STOPPED' };
    const motionStr = dirNames[status.last_action] || (status.is_moving ? 'MOVING' : 'STOPPED');
    hudMotionBadge.textContent = motionStr;

    if (status.is_moving) {
      hudState.textContent = motionStr;
      hudState.style.color = 'var(--accent-green)';
    } else {
      hudState.textContent = 'STOPPED';
      hudState.style.color = 'var(--accent-yellow)';
    }
  }

  function updateConnectionStatus(connected) {
    if (connected) {
      statusBadge.classList.add('connected');
      statusText.textContent = 'ARDUINO: ONLINE';
    } else {
      statusBadge.classList.remove('connected');
      statusText.textContent = 'ARDUINO: DISCONNECTED';
    }
  }

  // Steering & Tuning
  if (steerSelect) {
    steerSelect.addEventListener('change', () => {
      appendLog(`Switching to Steering Mode ${steerSelect.value}...`, 'sys');
      sendCommand(`K ${steerSelect.value}`);
    });
  }

  if (btnInvertDir) {
    btnInvertDir.addEventListener('click', () => {
      appendLog('Inverting Direction Polarity...', 'sys');
      sendCommand('I');
    });
  }

  if (btnTestDrive) {
    btnTestDrive.addEventListener('click', () => {
      appendLog('Testing Forward Drive (1.0 sec)...', 'sys');
      startMotion('F');
      setTimeout(() => stopMotion(), 1000);
    });
  }

  // Speed Control
  function setSpeed(value) {
    currentSpeed = parseInt(value, 10);
    speedSlider.value = currentSpeed;
    speedDisplay.textContent = currentSpeed;
    const pct = Math.round((currentSpeed / 255) * 100);
    speedPercent.textContent = `${pct}% SPEED`;

    presetButtons.forEach(btn => {
      btn.classList.toggle('active', parseInt(btn.dataset.speed, 10) === currentSpeed);
    });

    sendCommand('V', currentSpeed);
  }

  speedSlider.addEventListener('input', (e) => setSpeed(e.target.value));
  presetButtons.forEach(btn => {
    btn.addEventListener('click', () => setSpeed(btn.dataset.speed));
  });

  // Motor Balance / Power Trim Control
  function setBalance(value) {
    const bal = parseInt(value, 10);
    if (balanceSlider) balanceSlider.value = bal;
    let label = '';
    if (bal === 0) {
      label = '0% (EQUAL)';
    } else if (bal > 0) {
      label = `+${bal}% RIGHT BOOST`;
    } else {
      label = `${bal}% LEFT BOOST`;
    }
    if (currentBalanceBadge) currentBalanceBadge.textContent = label;
    if (balanceValueDisplay) balanceValueDisplay.textContent = label;

    if (balancePresetButtons) {
      balancePresetButtons.forEach(btn => {
        btn.classList.toggle('active', parseInt(btn.dataset.balance, 10) === bal);
      });
    }

    appendLog(`Adjusting Motor Balance to ${label}...`, 'sys');
    sendCommand(`T ${bal}`);
  }

  if (balanceSlider) {
    balanceSlider.addEventListener('input', (e) => setBalance(e.target.value));
  }

  if (balancePresetButtons) {
    balancePresetButtons.forEach(btn => {
      btn.addEventListener('click', () => setBalance(btn.dataset.balance));
    });
  }

  // Motion Triggers
  function startMotion(cmd) {
    // Check auto-brake safety
    if (cmd === 'F' && autoStopToggle.checked && latestDistanceCm !== null && latestDistanceCm <= 30.0) {
      appendLog(`[OBSTACLE ALERT] Obstacle ahead at ${latestDistanceCm} cm (<30cm)! Movement blocked.`, 'err');
      return;
    }

    activeCommand = cmd;
    Object.keys(dirButtons).forEach(k => {
      if (dirButtons[k]) dirButtons[k].classList.remove('active');
    });
    if (dirButtons[cmd]) dirButtons[cmd].classList.add('active');

    appendLog(`[MOTION] ${cmd} (Speed: ${currentSpeed})`, 'sys');
    sendCommand(cmd, currentSpeed);

    clearInterval(continuousDrivingTimer);
    if (cmd !== 'S') {
      continuousDrivingTimer = setInterval(() => {
        fetch('/api/heartbeat', { method: 'POST' }).catch(() => {});
      }, 350);
    }
  }

  function stopMotion() {
    clearInterval(continuousDrivingTimer);
    activeCommand = 'S';

    Object.keys(dirButtons).forEach(k => {
      if (dirButtons[k]) dirButtons[k].classList.remove('active');
    });
    if (dirButtons['S']) {
      dirButtons['S'].classList.add('active');
      setTimeout(() => {
        if (dirButtons['S']) dirButtons['S'].classList.remove('active');
      }, 250);
    }

    appendLog('[MOTION] STOP', 'sys');
    sendCommand('S');
  }

  // D-Pad Event Handlers
  Object.entries(dirButtons).forEach(([cmd, btn]) => {
    if (!btn) return;

    if (cmd === 'S') {
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        stopMotion();
      });
      return;
    }

    // Pointerdown: Start motion
    btn.addEventListener('pointerdown', (e) => {
      e.preventDefault();
      startMotion(cmd);
    });

    // Pointerup: Only stop if Hold-to-Move is checked!
    btn.addEventListener('pointerup', (e) => {
      e.preventDefault();
      if (holdModeToggle && holdModeToggle.checked) {
        stopMotion();
      }
    });

    // Pointerleave: If Hold-to-Move is checked and cursor leaves active button, stop
    btn.addEventListener('pointerleave', (e) => {
      if (holdModeToggle && holdModeToggle.checked && activeCommand === cmd) {
        stopMotion();
      }
    });

    // Click: For standard mouse click or tap when Hold-to-Move is OFF
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      if (holdModeToggle && !holdModeToggle.checked) {
        startMotion(cmd);
      }
    });
  });

  // Keyboard Shortcuts
  const keyMap = {
    'KeyW': 'F', 'ArrowUp': 'F',
    'KeyS': 'B', 'ArrowDown': 'B',
    'KeyA': 'L', 'ArrowLeft': 'L',
    'KeyD': 'R', 'ArrowRight': 'R',
    'Space': 'S'
  };

  const pressedKeys = new Set();

  window.addEventListener('keydown', (e) => {
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT') return;

    if (e.code === 'KeyP' && !e.repeat) {
      e.preventDefault();
      triggerSirenPulse(2.5);
      return;
    }

    if (e.code === 'KeyC' && !e.repeat) {
      e.preventDefault();
      toggleCameraChannel();
      return;
    }

    if (e.repeat) return;
    const cmd = keyMap[e.code];
    if (cmd) {
      e.preventDefault();
      pressedKeys.add(e.code);
      if (cmd === 'S') stopMotion();
      else startMotion(cmd);
    }
  });

  window.addEventListener('keyup', (e) => {
    const cmd = keyMap[e.code];
    if (cmd) {
      e.preventDefault();
      pressedKeys.delete(e.code);
      if (holdModeToggle.checked && pressedKeys.size === 0 && cmd !== 'S') {
        stopMotion();
      }
    }
  });

  // Virtual Joystick Canvas
  const canvas = document.getElementById('joystickCanvas');
  const ctx = canvas.getContext('2d');
  const centerX = canvas.width / 2;
  const centerY = canvas.height / 2;
  const maxRadius = 70;
  let joyPos = { x: centerX, y: centerY };
  let isDraggingJoy = false;

  function drawJoystick() {
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    ctx.beginPath();
    ctx.arc(centerX, centerY, maxRadius, 0, Math.PI * 2);
    ctx.strokeStyle = 'rgba(0, 240, 255, 0.25)';
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(centerX - maxRadius, centerY);
    ctx.lineTo(centerX + maxRadius, centerY);
    ctx.moveTo(centerX, centerY - maxRadius);
    ctx.lineTo(centerX, centerY + maxRadius);
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.08)';
    ctx.lineWidth = 1;
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(joyPos.x, joyPos.y, 26, 0, Math.PI * 2);
    const grad = ctx.createRadialGradient(joyPos.x, joyPos.y, 5, joyPos.x, joyPos.y, 26);
    grad.addColorStop(0, '#00f0ff');
    grad.addColorStop(1, '#0070f3');
    ctx.fillStyle = grad;
    ctx.shadowColor = '#00f0ff';
    ctx.shadowBlur = 12;
    ctx.fill();
    ctx.shadowBlur = 0;
  }

  function handleJoystickMove(clientX, clientY) {
    const rect = canvas.getBoundingClientRect();
    const x = clientX - rect.left - centerX;
    const y = clientY - rect.top - centerY;
    const dist = Math.hypot(x, y);

    let clampedX = x;
    let clampedY = y;
    if (dist > maxRadius) {
      clampedX = (x / dist) * maxRadius;
      clampedY = (y / dist) * maxRadius;
    }

    joyPos = { x: centerX + clampedX, y: centerY + clampedY };
    drawJoystick();

    if (dist > 20) {
      const angle = Math.atan2(y, x) * (180 / Math.PI);
      let cmd = 'S';
      if (angle >= -135 && angle <= -45) cmd = 'F';
      else if (angle >= 45 && angle <= 135) cmd = 'B';
      else if (angle > 135 || angle < -135) cmd = 'L';
      else if (angle > -45 && angle < 45) cmd = 'R';

      if (cmd !== activeCommand) startMotion(cmd);
    } else {
      if (activeCommand !== 'S') stopMotion();
    }
  }

  canvas.addEventListener('pointerdown', (e) => {
    isDraggingJoy = true;
    canvas.setPointerCapture(e.pointerId);
    handleJoystickMove(e.clientX, e.clientY);
  });

  canvas.addEventListener('pointermove', (e) => {
    if (isDraggingJoy) handleJoystickMove(e.clientX, e.clientY);
  });

  const releaseJoystick = () => {
    if (isDraggingJoy) {
      isDraggingJoy = false;
      joyPos = { x: centerX, y: centerY };
      drawJoystick();
      stopMotion();
    }
  };

  canvas.addEventListener('pointerup', releaseJoystick);
  canvas.addEventListener('pointercancel', releaseJoystick);
  drawJoystick();

  // Wiring Guide Modal
  const wiringModal = document.getElementById('wiringModal');
  document.getElementById('btnWiringGuide').addEventListener('click', () => {
    wiringModal.classList.add('active');
  });
  document.getElementById('btnCloseModal').addEventListener('click', () => {
    wiringModal.classList.remove('active');
  });
  wiringModal.addEventListener('click', (e) => {
    if (e.target === wiringModal) wiringModal.classList.remove('active');
  });

  // ==========================================================================
  // BACKGROUND POLLING LOOPS
  // ==========================================================================
  async function pollStatus() {
    try {
      const res = await fetch('/api/status');
      if (res.ok) {
        const data = await res.json();
        updateArduinoHUD(data);
      } else {
        updateConnectionStatus(false);
      }
    } catch {
      updateConnectionStatus(false);
    }
  }

  async function pollHardware() {
    try {
      const res = await fetch('/api/hardware/status');
      if (res.ok) {
        const data = await res.json();
        if (data.camera) updateCameraHUD(data.camera);
        if (data.siren) updateSirenHUD(data.siren);
        if (data.ultrasonic) updateUltrasonicHUD(data.ultrasonic);
      }
    } catch (_) {}
  }

  // Start polling routines
  pollStatus();
  pollHardware();
  heartbeatTimer = setInterval(pollStatus, 1500);
  hardwarePollTimer = setInterval(pollHardware, 250);

  // Start Zero-Lag Camera Loop
  fetchNextFrame();
});
