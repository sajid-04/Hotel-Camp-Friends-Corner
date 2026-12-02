document.addEventListener("DOMContentLoaded", () => {
    const paper = document.getElementById("paper-width");
    const error = document.getElementById("print-error");
    const status = document.getElementById("print-status");
    const button = document.getElementById("print-receipt");
    const handoff = document.getElementById("rawbt-handoff");
    const target = document.body.dataset.printTarget || "counter";
    const getSettings = () => window.HotelPrinting.getSettings(target);
    let printing = false;

    function updatePaper() {
        paper.value = getSettings().paper;
        document.body.classList.toggle("wide", paper.value === "80");
        handoff.hidden = true;
        handoff.removeAttribute("href");
    }
    updatePaper();
    window.addEventListener("hotel-print-settings-changed", updatePaper);
    paper.addEventListener("change", () => window.HotelPrinting.setPaper(paper.value, target));

    async function printReceipt() {
        if (printing) return;
        printing = true;
        button.disabled = true;
        error.hidden = true;
        handoff.hidden = true;
        status.textContent = "";
        try {
            const settings = getSettings();
            if (settings.method === "rawbt" || settings.method === "qz") {
                if (settings.method === "rawbt" && !/Android/i.test(navigator.userAgent)) {
                    throw new Error("RawBT handoff is for Android. Select system printing on this device.");
                }
                const url = new URL(window.location.href);
                url.search = new URLSearchParams({ format: "escpos", paper: settings.paper }).toString();
                const response = await fetch(url, { credentials: "same-origin", cache: "no-store" });
                if (response.redirected) throw new Error("Sign in again before printing.");
                const result = await response.json();
                if (!response.ok) throw new Error(result.error || `Receipt request failed (${response.status}).`);
                const current = getSettings();
                if (current.method !== settings.method || current.paper !== settings.paper) {
                    throw new Error("Printer settings changed while preparing the receipt. Try printing again.");
                }
                if (typeof result.data !== "string" || !/^[A-Za-z0-9+/]+={0,2}$/.test(result.data)) {
                    throw new Error("The printer receipt response was invalid.");
                }
                if (settings.method === "qz") {
                    status.textContent = "Sending to QZ Tray. Approve its security prompt if requested.";
                    await window.HotelPrinting.printQz(result.data, settings);
                    status.textContent = "Submitted to the selected printer through QZ Tray. Check the printer before retrying; physical printing is not confirmed.";
                } else {
                    handoff.href = `rawbt:base64,${result.data}`;
                    handoff.hidden = false;
                    status.textContent = "Requesting RawBT. If it does not open, tap the link below. Check the app/printer before retrying to avoid duplicate receipts; printing is not confirmed.";
                    handoff.click();
                }
            } else {
                await Promise.all([...document.querySelectorAll(".receipt img")].map(image => image.decode()));
                if (getSettings().method !== "system") {
                    throw new Error("Print method changed while preparing the receipt. Try printing again.");
                }
                status.textContent = "Print dialog requested. Select the printer and confirm; printing is not confirmed by this page.";
                window.print();
            }
        } catch (exception) {
            console.error("Could not prepare the receipt for printing.", exception);
            error.textContent = `${exception.message} Order status was not changed by printing. Fix printer settings and try Print receipt again.`;
            error.hidden = false;
        } finally {
            printing = false;
            button.disabled = false;
        }
    }
    button.addEventListener("click", printReceipt);
    const url = new URL(window.location.href);
    if (url.searchParams.get("autoprint") === "1") {
        // Consume this request before handing off; a reload must not automatically print again.
        url.searchParams.delete("autoprint");
        window.history.replaceState(null, "", url);
        printReceipt();
    }
});
