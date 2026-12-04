document.addEventListener("DOMContentLoaded", () => {
    const error = document.getElementById("print-error");
    const status = document.getElementById("print-status");
    const button = document.getElementById("print-receipt");
    const submission = document.getElementById("print-submission");
    const syncButton = document.getElementById("retry-alarm-sync");
    const handoff = document.getElementById("rawbt-handoff");
    const target = document.body.dataset.printTarget || "counter";
    let printing = false;

    async function synchronizeAlarm() {
        syncButton.disabled = true;
        try {
            const response = await fetch(submission.action, {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "Accept": "application/json",
                    "X-CSRFToken": submission.querySelector("[name=csrfmiddlewaretoken]").value,
                },
            });
            if (!response.ok || response.redirected) throw new Error(`Alarm synchronization failed (${response.status}).`);
            const result = await response.json();
            if (!result.submitted || result.order_id !== Number(document.body.dataset.orderId)) {
                throw new Error("Alarm synchronization response was invalid.");
            }
            syncButton.hidden = true;
            error.hidden = true;
        } catch (exception) {
            console.error("Could not synchronize the printed-order alarm.", exception);
            error.textContent = "Print submitted, but stopping the alarm on other devices could not be confirmed. Retry stopping the alarm; this does not print again.";
            error.hidden = false;
            syncButton.hidden = false;
        } finally {
            syncButton.disabled = false;
        }
    }

    async function printReceipt() {
        if (printing) return;
        printing = true;
        button.disabled = true;
        error.hidden = true;
        handoff.hidden = true;
        handoff.removeAttribute("href");
        status.textContent = "Preparing the 80 mm receipt...";
        try {
            const orderId = Number(document.body.dataset.orderId);
            if (!Number.isSafeInteger(orderId) || orderId <= 0) throw new Error("The receipt order ID was invalid.");
            const settings = window.HotelPrinting.getSettings(target);
            const url = new URL(window.location.href);
            url.search = new URLSearchParams({ format: "escpos", paper: "80" }).toString();
            const response = await fetch(url, { credentials: "same-origin", cache: "no-store" });
            if (response.redirected) throw new Error("Sign in again before printing.");
            if (!response.headers.get("content-type")?.includes("application/json")) {
                throw new Error(`Unexpected receipt response (${response.status}). No print job was sent.`);
            }
            const result = await response.json();
            if (!response.ok) throw new Error(result.error || `Receipt request failed (${response.status}).`);
            if (typeof result.data !== "string" || !/^[A-Za-z0-9+/]+={0,2}$/.test(result.data)) {
                throw new Error("The printer receipt response was invalid.");
            }
            if (settings.method === "rawbt") {
                handoff.href = `rawbt:base64,${result.data}`;
                handoff.hidden = false;
                status.textContent = "Requesting RawBT on Android. If it does not open, tap Open RawBT. Install RawBT and connect your Epson printer in the app first. The browser cannot confirm app opening, printing or cutting; check before retrying.";
                handoff.click();
                return;
            }
            status.textContent = "Sending to the saved Epson queue. Approve QZ's security prompt if requested.";
            await window.HotelPrinting.printQz(result.data, settings);
            const alarmWarning = window.HotelPrinting.notifyOrderHandled(orderId);
            status.textContent = "80 mm receipt and cut command submitted. Check the printer before retrying; physical printing and cutting are not confirmed.";
            if (alarmWarning) status.textContent += ` ${alarmWarning}`;
            await synchronizeAlarm();
        } catch (exception) {
            console.error("Could not print the receipt.", exception);
            status.textContent = "";
            error.textContent = `${exception.message} The order remains saved. Check the printer before retrying to avoid duplicates.`;
            error.hidden = false;
        } finally {
            printing = false;
            button.disabled = false;
        }
    }

    button.addEventListener("click", printReceipt);
    syncButton.addEventListener("click", synchronizeAlarm);
    const url = new URL(window.location.href);
    if (url.searchParams.get("autoprint") === "1") {
        // Consume before submitting; a reload must not send another print job.
        url.searchParams.delete("autoprint");
        window.history.replaceState(null, "", url);
        printReceipt();
    }
});
