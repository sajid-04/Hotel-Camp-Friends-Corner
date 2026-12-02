document.addEventListener("DOMContentLoaded", () => {
    const error = document.getElementById("table-order-error");
    document.querySelectorAll(".js-finish-table").forEach(form => {
        let busy = false;
        form.addEventListener("submit", async event => {
            event.preventDefault();
            if (busy) return;
            if (!window.confirm(`Finish ${form.dataset.label} - Rs. ${form.dataset.total}? This closes the bill and frees the table.`)) return;
            busy = true;
            const card = form.closest(".counter-table-card");
            const actions = card.querySelector("[data-table-actions]");
            const status = card.querySelector(".table-finish-status");
            actions.inert = true;
            error.hidden = true;
            const tab = window.HotelPrinting.reserveReceiptWindow();
            let opened = false;
            let saved = false;
            try {
                const response = await fetch(form.action, {
                    method: "POST", credentials: "same-origin", body: new FormData(form),
                    headers: { Accept: "application/json" },
                });
                if (response.redirected) throw new Error("Sign in again before finishing this table.");
                if (!response.headers.get("content-type")?.includes("application/json")) {
                    throw new Error(`Unexpected server response (${response.status}).`);
                }
                const result = await response.json();
                if (!response.ok) throw new Error(result.error || `Finish failed (${response.status}).`);
                if (typeof result.closed !== "boolean" || !result.print_url) throw new Error("The finish response could not be verified.");
                saved = true;
                const url = window.HotelPrinting.receiptUrl(result.print_url, true);
                const retry = card.querySelector(".table-bill-retry");
                retry.href = url;
                retry.hidden = false;
                actions.hidden = true;
                card.querySelector(".counter-eyebrow").textContent = `TABLE CLOSED - #${result.number}`;
                status.textContent = result.closed
                    ? "Finished and table released. Use Print final bill / retry if the print window was blocked. Check the counter printer before retrying."
                    : "Already finished. No automatic reprint was sent. Use the final bill link if needed.";
                if (result.closed && tab && !tab.closed) {
                    tab.location.replace(url);
                    opened = true;
                }
            } catch (exception) {
                console.error("Could not finish the table or prepare its bill.", exception);
                error.textContent = saved
                    ? "Table finished, but printing could not start. Use Print final bill / retry."
                    : `${exception.message} If the connection failed, retry this action; it will not close or print twice automatically.`;
                error.hidden = false;
            } finally {
                if (tab && !opened && !tab.closed) tab.close();
                actions.inert = false;
                busy = false;
            }
        });
    });
});
