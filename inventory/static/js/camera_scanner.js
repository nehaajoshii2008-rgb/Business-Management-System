/**
 * Reusable Camera Barcode Scanner Modal for POS Billing & Inventory SKU Entry.
 * Uses html5-qrcode (supports Code128, EAN-13, EAN-8, UPC-A, Code39, QR)
 * with native BarcodeDetector fallback for offline Chrome/Android WebView.
 */
(function () {
    let activeHtml5Qr = null;
    let activeStream = null;
    let activeDetectorTimer = null;
    let currentCallback = null;
    let scriptLoadPromise = null;

    function loadHtml5QrcodeLib() {
        if (window.Html5Qrcode) return Promise.resolve(true);
        if (scriptLoadPromise) return scriptLoadPromise;
        scriptLoadPromise = new Promise((resolve) => {
            const s = document.createElement('script');
            s.src = 'https://unpkg.com/html5-qrcode@2.3.8/html5-qrcode.min.js';
            s.async = true;
            s.onload = () => resolve(Boolean(window.Html5Qrcode));
            s.onerror = () => resolve(false);
            document.head.appendChild(s);
        });
        return scriptLoadPromise;
    }

    function playScanBeep() {
        try {
            const Ctx = window.AudioContext || window.webkitAudioContext;
            if (!Ctx) return;
            const ctx = new Ctx();
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.type = 'square';
            osc.frequency.setValueAtTime(1400, ctx.currentTime);
            gain.gain.setValueAtTime(0.08, ctx.currentTime);
            gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.12);
            osc.connect(gain);
            gain.connect(ctx.destination);
            osc.start();
            osc.stop(ctx.currentTime + 0.12);
        } catch (e) {}
    }

    async function stopCameraScanner() {
        if (activeDetectorTimer) {
            clearInterval(activeDetectorTimer);
            activeDetectorTimer = null;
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

    function handleScanHit(decodedText) {
        const clean = String(decodedText || '').trim();
        if (!clean) return;
        playScanBeep();
        stopCameraScanner();
        const modalEl = document.getElementById('cameraScannerModal');
        const inst = bootstrap.Modal.getInstance(modalEl);
        if (inst) inst.hide();
        if (typeof currentCallback === 'function') {
            currentCallback(clean);
        }
    }

    async function startNativeBarcodeDetector(readerEl, errEl) {
        if (!('BarcodeDetector' in window) || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            errEl.innerText = 'Camera scanner requires HTTPS (like Render) or localhost and camera permission.';
            errEl.classList.remove('d-none');
            return;
        }
        try {
            activeStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
            readerEl.innerHTML = '<video id="native-scan-video" autoplay playsinline muted style="width:100%; border-radius:8px; max-height:280px; object-fit:cover;"></video>';
            const video = document.getElementById('native-scan-video');
            video.srcObject = activeStream;
            const detector = new window.BarcodeDetector({
                formats: ['code_128', 'ean_13', 'ean_8', 'upc_a', 'upc_e', 'code_39', 'qr_code']
            });
            activeDetectorTimer = setInterval(async () => {
                if (!video || video.readyState < 2) return;
                try {
                    const barcodes = await detector.detect(video);
                    if (barcodes && barcodes.length > 0 && barcodes[0].rawValue) {
                        handleScanHit(barcodes[0].rawValue);
                    }
                } catch (e) {}
            }, 250);
        } catch (err) {
            errEl.innerText = 'Could not access camera. Allow camera permission in browser settings.';
            errEl.classList.remove('d-none');
        }
    }

    window.openCameraBarcodeScanner = async function (onDetected) {
        currentCallback = onDetected;
        const modalEl = document.getElementById('cameraScannerModal');
        const errEl = document.getElementById('cam-scan-error');
        const statusEl = document.getElementById('cam-scan-status');
        const readerEl = document.getElementById('cam-qr-reader');

        errEl.classList.add('d-none');
        statusEl.innerText = 'Starting camera... Point camera at product barcode.';
        readerEl.innerHTML = '';

        const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
        modal.show();

        modalEl.addEventListener('hidden.bs.modal', stopCameraScanner, { once: true });

        const libLoaded = await loadHtml5QrcodeLib();
        if (libLoaded && window.Html5Qrcode) {
            try {
                activeHtml5Qr = new window.Html5Qrcode('cam-qr-reader');
                await activeHtml5Qr.start(
                    { facingMode: 'environment' },
                    { fps: 12, qrbox: { width: 260, height: 140 } },
                    (decodedText) => handleScanHit(decodedText),
                    () => {}
                );
                statusEl.innerText = 'Camera live — hold barcode steady inside the box.';
                return;
            } catch (err) {
                await stopCameraScanner();
            }
        }

        await startNativeBarcodeDetector(readerEl, errEl);
    };
})();
