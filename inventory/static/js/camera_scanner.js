/**
 * High-Speed Camera Barcode Scanner for POS & Inventory.
 * Optimizations:
 * 1. Hardware-accelerated native BarcodeDetector first when supported (~10ms/frame).
 * 2. Background preload of html5-qrcode so non-BarcodeDetector browsers start instantly.
 * 3. Restricted retail barcode formats (Code128/EAN/UPC/Code39/QR) + disableFlip + 25 fps.
 * 4. Optional Continuous Multi-Item Scan mode with 1.4s duplicate cooldown.
 */
(function () {
    let activeHtml5Qr = null;
    let activeStream = null;
    let activeRafId = null;
    let currentCallback = null;
    let libPromise = null;
    let continuousEnabled = false;
    let lastHitCode = '';
    let lastHitAt = 0;

    // Load bundled local vendor scanner first so scanning works 100% offline
    const CDN_URLS = [
        '/static/vendor/html5-qrcode.min.js',
        'https://cdn.jsdelivr.net/npm/html5-qrcode@2.3.8/html5-qrcode.min.js',
        'https://unpkg.com/html5-qrcode@2.3.8/html5-qrcode.min.js',
    ];

    function loadScriptUrl(url) {
        return new Promise((resolve) => {
            const s = document.createElement('script');
            s.src = url;
            s.async = true;
            s.onload = () => resolve(Boolean(window.Html5Qrcode));
            s.onerror = () => resolve(false);
            document.head.appendChild(s);
        });
    }

    async function loadHtml5QrcodeLib() {
        if (window.Html5Qrcode) return true;
        if (!libPromise) {
            libPromise = (async () => {
                for (const url of CDN_URLS) {
                    const ok = await loadScriptUrl(url);
                    if (ok) return true;
                }
                return false;
            })();
        }
        const loaded = await libPromise;
        if (!loaded) libPromise = null;
        return loaded;
    }

    // Background-warm the scanner JS library only if native BarcodeDetector is absent
    document.addEventListener('DOMContentLoaded', () => {
        if (!('BarcodeDetector' in window)) {
            setTimeout(() => { loadHtml5QrcodeLib(); }, 900);
        }
    });

    function playScanBeep() {
        try {
            const Ctx = window.AudioContext || window.webkitAudioContext;
            if (!Ctx) return;
            const ctx = new Ctx();
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.type = 'square';
            osc.frequency.setValueAtTime(1500, ctx.currentTime);
            gain.gain.setValueAtTime(0.08, ctx.currentTime);
            gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.09);
            osc.connect(gain);
            gain.connect(ctx.destination);
            osc.start();
            osc.stop(ctx.currentTime + 0.09);
        } catch (e) {}
    }

    async function stopCameraScanner() {
        if (activeRafId) {
            cancelAnimationFrame(activeRafId);
            activeRafId = null;
        }
        if (activeHtml5Qr) {
            try {
                if (activeHtml5Qr.isScanning) {
                    await activeHtml5Qr.stop();
                }
                activeHtml5Qr.clear();
            } catch (e) {}
            activeHtml5Qr = null;
        }
        if (activeStream) {
            activeStream.getTracks().forEach(t => t.stop());
            activeStream = null;
        }
    }

    function isContinuousActive() {
        const cb = document.getElementById('cam-continuous-check');
        return continuousEnabled && cb && cb.checked;
    }

    function handleScanHit(decodedText) {
        const clean = String(decodedText || '').trim();
        if (!clean) return;

        const now = Date.now();
        // Prevent scanning the same label 10 times in one second
        if (clean === lastHitCode && (now - lastHitAt) < 1400) {
            return;
        }
        lastHitCode = clean;
        lastHitAt = now;

        playScanBeep();

        if (isContinuousActive()) {
            const statusEl = document.getElementById('cam-scan-status');
            if (statusEl) {
                statusEl.innerHTML = `<span class="text-success fw-bold">Scanned: ${clean}</span> — ready for next item...`;
            }
            if (typeof currentCallback === 'function') {
                currentCallback(clean);
            }
            return;
        }

        stopCameraScanner();
        const modalEl = document.getElementById('cameraScannerModal');
        const inst = bootstrap.Modal.getInstance(modalEl);
        if (inst) inst.hide();
        if (typeof currentCallback === 'function') {
            currentCallback(clean);
        }
    }

    async function populateCameraListIfAvailable(chosenId) {
        const selectEl = document.getElementById('cam-device-select');
        const selectWrap = document.getElementById('cam-device-wrap');
        if (!selectEl || !selectWrap || !navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return;
        try {
            const devices = await navigator.mediaDevices.enumerateDevices();
            const cams = devices.filter(d => d.kind === 'videoinput');
            if (cams.length > 1) {
                selectEl.innerHTML = cams.map((c, idx) => `<option value="${c.deviceId}">${c.label || ('Camera ' + (idx + 1))}</option>`).join('');
                if (chosenId) selectEl.value = chosenId;
                selectWrap.classList.remove('d-none');
            }
        } catch (e) {}
    }

    async function startNativeFastDetector(readerEl, errEl, statusEl, explicitDeviceId) {
        if (!('BarcodeDetector' in window) || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            return false;
        }

        let detector;
        try {
            detector = new window.BarcodeDetector({
                formats: ['code_128', 'ean_13', 'ean_8', 'upc_a', 'upc_e', 'code_39', 'qr_code']
            });
        } catch (e) {
            return false;
        }

        const videoConstraints = explicitDeviceId
            ? { deviceId: { exact: explicitDeviceId }, width: { ideal: 1280 }, height: { ideal: 720 } }
            : { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } };

        for (const cons of [{ video: videoConstraints }, { video: true }]) {
            try {
                activeStream = await navigator.mediaDevices.getUserMedia(cons);
                break;
            } catch (e) {
                activeStream = null;
            }
        }
        if (!activeStream) {
            return false;
        }

        // Request continuous autofocus when supported by phone/laptop camera
        try {
            const track = activeStream.getVideoTracks()[0];
            if (track && track.getCapabilities) {
                const caps = track.getCapabilities();
                if (caps.focusMode && caps.focusMode.includes('continuous')) {
                    await track.applyConstraints({ advanced: [{ focusMode: 'continuous' }] });
                }
                await populateCameraListIfAvailable(track.getSettings ? track.getSettings().deviceId : '');
            }
        } catch (e) {}

        readerEl.innerHTML = '<video id="native-scan-video" autoplay playsinline muted style="width:100%; border-radius:8px; max-height:280px; object-fit:cover;"></video>';
        const video = document.getElementById('native-scan-video');
        video.srcObject = activeStream;
        try { await video.play(); } catch (e) {}

        errEl.classList.add('d-none');
        statusEl.innerText = 'Fast scanner active — hold barcode in view.';

        let busy = false;
        let lastRun = 0;
        const scanTick = async (ts) => {
            if (!activeStream) return;
            if (!busy && (ts - lastRun) >= 55 && video.readyState >= 2) {
                busy = true;
                lastRun = ts;
                try {
                    const hits = await detector.detect(video);
                    if (hits && hits.length > 0 && hits[0].rawValue) {
                        handleScanHit(hits[0].rawValue);
                    }
                } catch (e) {}
                busy = false;
            }
            if (activeStream) {
                activeRafId = requestAnimationFrame(scanTick);
            }
        };
        activeRafId = requestAnimationFrame(scanTick);
        return true;
    }

    async function startHtml5QrFast(cameraTarget, statusEl, errEl) {
        await stopCameraScanner();
        const readerEl = document.getElementById('cam-qr-reader');
        readerEl.innerHTML = '';

        const Fmt = window.Html5QrcodeSupportedFormats;
        const formatsToSupport = Fmt ? [
            Fmt.CODE_128,
            Fmt.EAN_13,
            Fmt.EAN_8,
            Fmt.UPC_A,
            Fmt.UPC_E,
            Fmt.CODE_39,
            Fmt.QR_CODE,
        ] : undefined;

        activeHtml5Qr = new window.Html5Qrcode('cam-qr-reader', {
            formatsToSupport: formatsToSupport,
            experimentalFeatures: { useBarCodeDetectorIfSupported: true },
            verbose: false,
        });

        const config = {
            fps: 25,
            disableFlip: true,
            qrbox: (viewfinderWidth, viewfinderHeight) => {
                const w = Math.max(200, Math.min(viewfinderWidth - 16, Math.floor(viewfinderWidth * 0.90)));
                const h = Math.max(100, Math.min(viewfinderHeight - 16, Math.floor(viewfinderHeight * 0.48)));
                return { width: w, height: h };
            },
            videoConstraints: {
                width: { ideal: 1280 },
                height: { ideal: 720 },
            },
        };

        await activeHtml5Qr.start(
            cameraTarget,
            config,
            (decodedText) => handleScanHit(decodedText),
            () => {}
        );
        errEl.classList.add('d-none');
        statusEl.innerText = 'Fast scanner active — hold barcode inside the box.';
    }

    window.switchScannerCamera = async function () {
        const selectEl = document.getElementById('cam-device-select');
        const errEl = document.getElementById('cam-scan-error');
        const statusEl = document.getElementById('cam-scan-status');
        const readerEl = document.getElementById('cam-qr-reader');
        if (!selectEl || !selectEl.value) return;

        statusEl.innerText = 'Switching camera...';
        await stopCameraScanner();
        if (await startNativeFastDetector(readerEl, errEl, statusEl, selectEl.value)) {
            return;
        }
        if (window.Html5Qrcode) {
            try {
                await startHtml5QrFast(selectEl.value, statusEl, errEl);
                return;
            } catch (err) {
                errEl.innerText = `Camera switch failed: ${err?.message || err}`;
                errEl.classList.remove('d-none');
            }
        }
    };

    window.scanBarcodeFromImageFile = async function (inputEl) {
        const errEl = document.getElementById('cam-scan-error');
        const statusEl = document.getElementById('cam-scan-status');
        const file = inputEl.files && inputEl.files[0];
        if (!file) return;

        errEl.classList.add('d-none');
        statusEl.innerText = 'Reading barcode from image...';

        if ('BarcodeDetector' in window && window.createImageBitmap) {
            try {
                const bmp = await createImageBitmap(file);
                const det = new window.BarcodeDetector({ formats: ['code_128', 'ean_13', 'ean_8', 'upc_a', 'code_39', 'qr_code'] });
                const hits = await det.detect(bmp);
                if (hits && hits.length > 0 && hits[0].rawValue) {
                    handleScanHit(hits[0].rawValue);
                    inputEl.value = '';
                    return;
                }
            } catch (e) {}
        }

        const libLoaded = await loadHtml5QrcodeLib();
        if (libLoaded && window.Html5Qrcode) {
            try {
                await stopCameraScanner();
                const fileScanner = new window.Html5Qrcode('cam-qr-reader');
                const decoded = await fileScanner.scanFile(file, false);
                try { fileScanner.clear(); } catch (e) {}
                handleScanHit(decoded);
                inputEl.value = '';
                return;
            } catch (e) {}
        }

        errEl.innerText = 'No clear barcode detected in image. Try closer photo with good lighting.';
        errEl.classList.remove('d-none');
        inputEl.value = '';
    };

    async function launchScannerEngine() {
        const errEl = document.getElementById('cam-scan-error');
        const statusEl = document.getElementById('cam-scan-status');
        const readerEl = document.getElementById('cam-qr-reader');
        const selectEl = document.getElementById('cam-device-select');
        const selectWrap = document.getElementById('cam-device-wrap');

        if (!window.isSecureContext && location.hostname !== 'localhost' && location.hostname !== '127.0.0.1') {
            errEl.innerText = 'Camera requires HTTPS (Render) or localhost.';
            errEl.classList.remove('d-none');
            return;
        }

        // 1. Try hardware-accelerated native BarcodeDetector first (instant startup, ~55ms scan loop)
        if (await startNativeFastDetector(readerEl, errEl, statusEl, '')) {
            return;
        }

        // 2. Fallback to preloaded html5-qrcode at 25fps + narrow retail formats
        const libLoaded = await loadHtml5QrcodeLib();
        if (libLoaded && window.Html5Qrcode) {
            try {
                const cameras = await window.Html5Qrcode.getCameras();
                if (cameras && cameras.length > 0) {
                    if (selectEl && selectWrap) {
                        selectEl.innerHTML = cameras.map(c => `<option value="${c.id}">${c.label || 'Camera'}</option>`).join('');
                        const backCam = cameras.find(c => /back|rear|environment/i.test(c.label || ''));
                        const chosen = backCam || cameras[0];
                        selectEl.value = chosen.id;
                        selectWrap.classList.toggle('d-none', cameras.length < 2);
                    }
                    const chosenId = (selectEl && selectEl.value) ? selectEl.value : cameras[0].id;
                    await startHtml5QrFast(chosenId, statusEl, errEl);
                    return;
                }
            } catch (e) {}

            for (const target of [{ facingMode: { ideal: 'environment' } }, { facingMode: 'user' }]) {
                try {
                    await startHtml5QrFast(target, statusEl, errEl);
                    return;
                } catch (e) {
                    await stopCameraScanner();
                }
            }
        }

        errEl.innerText = 'Could not start camera. Allow camera permission in browser settings or use "Scan Photo / Upload".';
        errEl.classList.remove('d-none');
    }

    window.onScannerContinuousChange = function () {
        const cb = document.getElementById('cam-continuous-check');
        if (cb) {
            localStorage.setItem('vs_scanner_continuous', cb.checked ? '1' : '0');
        }
    };

    window.openCameraBarcodeScanner = function (onDetected, options = {}) {
        currentCallback = onDetected;
        continuousEnabled = Boolean(options.allowContinuous);
        lastHitCode = '';
        lastHitAt = 0;

        const modalEl = document.getElementById('cameraScannerModal');
        const errEl = document.getElementById('cam-scan-error');
        const statusEl = document.getElementById('cam-scan-status');
        const readerEl = document.getElementById('cam-qr-reader');
        const selectWrap = document.getElementById('cam-device-wrap');
        const fileInput = document.getElementById('cam-image-file-input');
        const contWrap = document.getElementById('cam-continuous-wrap');
        const contCheck = document.getElementById('cam-continuous-check');

        errEl.classList.add('d-none');
        if (selectWrap) selectWrap.classList.add('d-none');
        if (fileInput) fileInput.value = '';
        if (contWrap && contCheck) {
            contWrap.classList.toggle('d-none', !continuousEnabled);
            contCheck.checked = continuousEnabled && localStorage.getItem('vs_scanner_continuous') === '1';
        }
        statusEl.innerText = 'Opening fast camera...';
        readerEl.innerHTML = '';

        modalEl.addEventListener('shown.bs.modal', () => {
            launchScannerEngine();
        }, { once: true });

        modalEl.addEventListener('hidden.bs.modal', () => {
            stopCameraScanner();
        }, { once: true });

        const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
        modal.show();
    };
})();
