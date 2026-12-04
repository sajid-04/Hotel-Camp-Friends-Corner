(() => {
    const key = "hotel-receipt-printing";
    const android = /Android/i.test(navigator.userAgent);
    const defaults = { method: "qz", paper: "80", automatic: true, printer: "", kitchenPrinter: "", kitchenPaper: "80" };
    const qzSource = document.currentScript.dataset.qzSrc;
    let connectorLoading = null;
    let connecting = null;
    let settings = { ...defaults };
    let storageError = "";
    try {
        const saved = JSON.parse(localStorage.getItem(key) || "null");
        if (saved !== null) {
            if (!["system", "rawbt", "qz"].includes(saved.method) || !["58", "80"].includes(saved.paper) ||
                typeof saved.automatic !== "boolean" ||
                (saved.printer !== undefined && typeof saved.printer !== "string") ||
                (saved.kitchenPrinter !== undefined && typeof saved.kitchenPrinter !== "string") ||
                (saved.kitchenPaper !== undefined && !["58", "80"].includes(saved.kitchenPaper))) {
                throw new Error("Invalid saved printer preferences.");
            }
            settings = { ...defaults, ...saved, method: "qz", paper: "80", kitchenPaper: "80", automatic: true };
        }
    } catch (exception) {
        console.error("Could not read printer preferences.", exception);
        storageError = "Could not read saved preferences. QZ printing is selected; choose and save your exact Epson queue again.";
    }

    function updateFields() {
        document.querySelectorAll("[data-print-setting]").forEach(input => {
            const setting = input.dataset.printSetting;
            if (setting === "automatic") input.checked = settings.automatic;
            else input.value = settings[setting];
        });
        document.querySelectorAll("[data-qz-settings]").forEach(panel => { panel.hidden = false; });
    }

    function save(name, value) {
        settings[name] = value;
        let message = "Saved for this browser.";
        try {
            localStorage.setItem(key, JSON.stringify(settings));
        } catch (exception) {
            console.error("Could not save printer preferences.", exception);
            message = "Could not save preferences. Your choices apply to this page only.";
        }
        document.querySelectorAll("[data-print-settings-status]").forEach(status => {
            status.textContent = message;
        });
        updateFields();
        window.dispatchEvent(new Event("hotel-print-settings-changed"));
    }

    async function connectQz() {
        if (!window.qz) {
            if (!connectorLoading) {
                connectorLoading = new Promise((resolve, reject) => {
                    const script = document.createElement("script");
                    script.src = qzSource;
                    script.onload = resolve;
                    script.onerror = () => reject(new Error("Could not load the QZ connector. Reload the page and retry."));
                    document.head.appendChild(script);
                }).catch(exception => {
                    connectorLoading = null;
                    throw exception;
                });
            }
            await connectorLoading;
        }
        if (!window.qz.websocket.isActive()) {
            if (!connecting) {
                connecting = window.qz.websocket.connect({ host: "localhost", usingSecure: true, retries: 0 })
                    .catch(exception => {
                        console.error("Could not connect to QZ Tray.", exception);
                        throw new Error("Cannot connect to QZ Tray. Install and start it on this computer, and allow the website connection in QZ.");
                    })
                    .finally(() => { connecting = null; });
            }
            await connecting;
        }
        return window.qz;
    }

    window.HotelPrinting = {
        notifyOrderHandled(orderId) {
            window.HotelOrderSound?.acknowledge(orderId);
            try {
                if (!window.BroadcastChannel) throw new Error("This browser does not support cross-tab order alarms.");
                const channel = new BroadcastChannel("hotel-order-handled");
                channel.postMessage({ orderId });
                channel.close();
                return "";
            } catch (exception) {
                console.error("Could not stop order alarms in other tabs.", exception);
                return "Could not stop alarms in other tabs immediately. They will stop on the next order check.";
            }
        },
        getSettings: (target = "counter") => target === "kitchen"
            ? { ...settings, target, method: "qz", printer: settings.kitchenPrinter, paper: settings.kitchenPaper }
            : { ...settings, method: android ? "rawbt" : "qz" },
        reserveReceiptWindow() {
            let tab = null;
            try {
                tab = window.open("about:blank", "_blank");
                if (tab) {
                    tab.opener = null;
                    tab.document.title = "Preparing order receipt";
                    tab.document.body.textContent = "Waiting for the order to be saved. No print request has been sent yet.";
                }
                return tab;
            } catch (exception) {
                console.error("Could not reserve the receipt window.", exception);
                if (tab && !tab.closed) tab.close();
                return null;
            }
        },
        receiptUrl(url, automatic = false) {
            const receipt = new URL(url, window.location.origin);
            if (automatic) receipt.searchParams.set("autoprint", "1");
            return receipt.href;
        },
        async printQz(data, expected) {
            if (/Android/i.test(navigator.userAgent)) {
                throw new Error(expected.target === "kitchen"
                    ? "Kitchen LAN printing needs QZ Tray on the hotel computer. Open this batch there to print."
                    : "Use the hotel Windows computer with QZ Tray to print this receipt.");
            }
            if (!expected.printer.trim()) throw new Error(expected.target === "kitchen"
                ? "Choose the kitchen LAN printer queue at /admin/customer/order/printer-setup/ first. No counter printer was used."
                : "Save your exact Epson queue once at /admin/customer/order/printer-setup/ before printing.");
            const qz = await connectQz();
            const printers = await qz.printers.find();
            if (!printers.includes(expected.printer)) {
                throw new Error("The saved printer is not installed. Use Find printers and select the exact Epson printer.");
            }
            const current = window.HotelPrinting.getSettings(expected.target);
            if (current.method !== "qz" || current.printer !== expected.printer || current.paper !== expected.paper) {
                throw new Error("Printer settings changed. Try printing again.");
            }
            const config = qz.configs.create(expected.printer, { copies: 1, jobName: expected.target === "kitchen" ? "Friends Corner kitchen KOT" : "Friends Corner receipt" });
            await qz.print(config, [{ type: "raw", format: "command", flavor: "base64", data }]);
        },
    };

    document.addEventListener("DOMContentLoaded", () => {
        document.querySelectorAll(".hotel-printer-settings").forEach(panel => {
            const status = panel.querySelector("[data-print-settings-status]");
            status.textContent = storageError;
            panel.querySelectorAll("[data-print-setting]").forEach(input => {
                const name = input.dataset.printSetting;
                input.addEventListener("change", () => {
                    save(name, name === "automatic" ? input.checked : input.value);
                });
            });
            const find = panel.querySelector("[data-find-printers]");
            const list = panel.querySelector("[data-installed-printers]");
            const kitchenList = panel.querySelector("[data-kitchen-printers]");
            find.addEventListener("click", async () => {
                find.disabled = true;
                status.textContent = "Connecting to QZ Tray. Approve its security prompt if requested.";
                try {
                    if (/Android/i.test(navigator.userAgent)) {
                        throw new Error("Use the hotel Windows computer with QZ Tray to find printers.");
                    }
                    const qz = await connectQz();
                    const printers = await qz.printers.find();
                    list.replaceChildren(new Option("Choose an installed printer", ""));
                    printers.forEach(name => list.add(new Option(name, name)));
                    kitchenList.replaceChildren(new Option("Choose a kitchen LAN printer", ""));
                    printers.forEach(name => kitchenList.add(new Option(name, name)));
                    if (printers.includes(settings.kitchenPrinter)) kitchenList.value = settings.kitchenPrinter;
                    if (printers.includes(settings.printer)) list.value = settings.printer;
                    status.textContent = printers.length
                        ? "Choose your Epson thermal printer below. Finding printers does not print anything."
                        : "No printers found. Install the Epson Windows driver and connect the printer.";
                } catch (exception) {
                    console.error("Could not find printers.", exception);
                    status.textContent = exception.message;
                } finally {
                    find.disabled = false;
                }
            });
            list.addEventListener("change", () => {
                if (list.value) save("printer", list.value);
            });
            kitchenList.addEventListener("change", () => save("kitchenPrinter", kitchenList.value));
        });
        updateFields();
    });
})();
