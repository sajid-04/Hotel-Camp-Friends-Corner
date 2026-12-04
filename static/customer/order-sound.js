document.addEventListener("DOMContentLoaded", () => {
    const messages = document.querySelectorAll("[data-order-sound-status]");
    let audio = null;
    let enabled = false;
    let pendingIds = new Set();
    let previousIds = null;
    let ringingIds = new Set();
    const handledIds = new Set();
    let nodes = [];
    let endTimer = null;

    function message(text) {
        messages.forEach(element => {
            element.textContent = text;
            element.hidden = !text;
        });
    }

    function stop() {
        if (endTimer !== null) clearTimeout(endTimer);
        endTimer = null;
        nodes.forEach(({ oscillator, gain }) => {
            oscillator.stop();
            oscillator.disconnect();
            gain.disconnect();
        });
        nodes = [];
        ringingIds.clear();
    }

    function acknowledge(id) {
        if (!Number.isSafeInteger(id) || id <= 0) return;
        handledIds.add(id);
        ringingIds.delete(id);
        if (endTimer !== null && ringingIds.size === 0) {
            stop();
            message("");
        }
    }

    function ring(ids) {
        if (!enabled || !audio || audio.state !== "running") {
            enable();
            return;
        }
        stop();
        ringingIds = new Set(ids);
        const start = audio.currentTime;
        try {
            const melody = [784, 988, 1175, 1568, 1319, 1175, 988, 1175];
            for (const layer of [{ octave: 1, volume: 0.32 }, { octave: 2, volume: 0.1 }]) {
                const oscillator = audio.createOscillator();
                const gain = audio.createGain();
                oscillator.type = "triangle";
                gain.gain.setValueAtTime(0, start);
                for (let note = 0; note < 40; note++) {
                    const time = start + note * 0.25;
                    oscillator.frequency.setValueAtTime(melody[note % melody.length] * layer.octave, time);
                    gain.gain.setValueAtTime(0, time);
                    gain.gain.linearRampToValueAtTime(layer.volume, time + 0.02);
                    gain.gain.linearRampToValueAtTime(layer.volume * 0.5, time + 0.17);
                    gain.gain.linearRampToValueAtTime(0, time + 0.24);
                }
                oscillator.connect(gain);
                gain.connect(audio.destination);
                nodes.push({ oscillator, gain });
                oscillator.start(start);
                oscillator.stop(start + 10);
            }
            message("");
            endTimer = setTimeout(() => {
                stop();
                message("");
            }, 10000);
        } catch (exception) {
            console.error("Could not play the order alarm.", exception);
            stop();
            enabled = false;
            message("Could not play the order alarm. Tap anywhere on this page to retry.");
        }
    }

    function activate() {
        if (enabled || audio.state !== "running") return;
        enabled = true;
        message("");
        const unhandledIds = [...pendingIds].filter(id => !handledIds.has(id));
        if (unhandledIds.length) ring(unhandledIds);
    }

    async function enable() {
        if (enabled) return;
        try {
            const Audio = window.AudioContext || window.webkitAudioContext;
            if (!Audio) throw new Error("This browser does not support Web Audio.");
            if (!audio) {
                audio = new Audio();
                audio.addEventListener("statechange", () => {
                    if (audio.state === "running") {
                        activate();
                    } else if (enabled) {
                        stop();
                        enabled = false;
                        message("Browser paused order sound. Tap anywhere on this page to resume.");
                    }
                });
            }
            if (audio.state !== "running") {
                message("Browser needs a tap on this page to allow order sound. Keep device volume on.");
                await audio.resume();
            }
            if (audio.state !== "running") throw new Error("Browser blocked audio playback.");
            activate();
        } catch (exception) {
            console.error("Could not enable order sound.", exception);
            enabled = false;
            message("Sound could not be enabled. Allow audio in your browser and tap anywhere on this page to retry.");
        }
    }
    for (const event of ["pointerdown", "touchend", "click", "keydown"]) {
        document.addEventListener(event, enable, { capture: true });
    }

    window.HotelOrderSound = {
        acknowledge,
        update(ids) {
            pendingIds = new Set(ids);
            for (const id of [...ringingIds]) {
                if (!pendingIds.has(id)) ringingIds.delete(id);
            }
            if (endTimer !== null && ringingIds.size === 0) {
                stop();
                message("");
            }
            for (const id of handledIds) {
                if (!pendingIds.has(id)) handledIds.delete(id);
            }
            const newIds = [...pendingIds].filter(id =>
                !handledIds.has(id) && (previousIds === null || !previousIds.has(id)));
            previousIds = new Set(pendingIds);
            if (newIds.length) ring([...ringingIds, ...newIds]);
        },
    };
    if (window.BroadcastChannel) {
        const channel = new BroadcastChannel("hotel-order-handled");
        channel.addEventListener("message", event => acknowledge(event.data?.orderId));
        window.addEventListener("pagehide", () => channel.close());
    }
    message("");
    window.addEventListener("pagehide", stop);
});
