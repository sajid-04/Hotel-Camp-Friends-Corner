document.addEventListener("DOMContentLoaded", () => {
    const root = document.getElementById("hotel-order-alerts");
    if (!root) return;

    const dialog = document.getElementById("hotel-order-dialog");
    const trigger = document.getElementById("hotel-open-order-alert");
    const count = document.getElementById("hotel-order-alert-count");
    const status = document.getElementById("hotel-order-alert-status");
    const error = document.getElementById("order-dialog-error");
    const form = document.getElementById("order-dialog-accept");
    const pendingPanel = document.getElementById("order-dialog-pending");
    const acceptedPanel = document.getElementById("order-dialog-accepted");
    const title = document.getElementById("order-dialog-title");
    const summary = document.getElementById("order-dialog-summary");
    let currentOrder = null;
    let acceptedOrder = null;
    let lastAcceptedId = null;
    let previousIds = null;
    let dismissedId = null;
    let checking = false;
    let handledVersion = 0;

    function showError(message) {
        status.hidden = false;
        status.textContent = message;
    }

    function closeDialog() {
        if (!dialog.hasAttribute("open")) return;
        if (typeof dialog.close === "function") dialog.close();
        else dialog.removeAttribute("open");
    }

    function dismiss() {
        if (acceptedOrder) {
            const completedId = acceptedOrder.id;
            acceptedOrder = null;
            dismissedId = completedId;
            closeDialog();
            if (currentOrder && currentOrder.id !== completedId) openDialog();
            refresh();
            return;
        }
        if (currentOrder) dismissedId = currentOrder.id;
        closeDialog();
    }

    function renderOrder(order) {
        currentOrder = order;
        document.getElementById("order-dialog-number").textContent = `#${order.number}`;
        document.getElementById("order-dialog-type").textContent = order.fulfillment;
        document.getElementById("order-dialog-customer").textContent = order.customer;
        document.getElementById("order-dialog-total").textContent = `₹${order.total}`;
        const items = document.getElementById("order-dialog-items");
        items.replaceChildren();
        order.items.forEach((item) => {
            const line = document.createElement("li");
            line.textContent = `${item.quantity} × ${item.name}`;
            items.appendChild(line);
        });
        form.action = order.accept_url;
        form.hidden = !order.can_accept;
        document.getElementById("order-dialog-details").href = order.detail_url;
    }

    function openDialog() {
        if (!currentOrder || currentOrder.id === lastAcceptedId || dialog.hasAttribute("open")) return;
        pendingPanel.hidden = false;
        acceptedPanel.hidden = true;
        title.textContent = "New order received";
        summary.textContent = "Review and accept this order.";
        error.hidden = true;
        if (typeof dialog.showModal === "function") {
            dialog.showModal();
        } else {
            dialog.setAttribute("open", "");
        }
    }

    function showAccepted(order) {
        acceptedOrder = order;
        lastAcceptedId = order.id;
        dismissedId = order.id;
        pendingPanel.hidden = true;
        acceptedPanel.hidden = false;
        title.textContent = "Order accepted";
        summary.textContent = "Your order is ready to print.";
        document.getElementById("order-accepted-number").textContent = `#${order.number}`;
        document.getElementById("order-accepted-print").href = window.HotelPrinting.receiptUrl(order.print_url, true);
        error.hidden = true;
        if (!dialog.hasAttribute("open")) {
            if (typeof dialog.showModal === "function") dialog.showModal();
            else dialog.setAttribute("open", "");
        }
        document.getElementById("order-accepted-print").focus();
    }

    function updateAcceptedOrder(order, submittedForm) {
        document.querySelectorAll(".js-accept-order").forEach((item) => {
            if (item !== form && item.action === submittedForm.action) {
                item.hidden = true;
            }
        });
        const container = document.querySelector(`[data-order-id="${order.id}"]`);
        if (container) {
            const label = container.querySelector("[data-order-status]");
            if (label) label.textContent = "Confirmed";
            if (container.classList.contains("hotel-order-detail")) {
                const statusField = document.getElementById("id_status");
                if (statusField) statusField.value = "confirmed";
            }
        }
    }

    trigger.addEventListener("click", () => {
        if (acceptedOrder) return;
        dismissedId = null;
        openDialog();
    });
    document.getElementById("order-dialog-later").addEventListener("click", dismiss);
    document.getElementById("order-accepted-later").addEventListener("click", dismiss);
    document.getElementById("order-accepted-print").addEventListener("click", dismiss);
    dialog.addEventListener("cancel", (event) => {
        event.preventDefault();
        dismiss();
    });

    async function refresh() {
        if (checking) return;
        checking = true;
        const version = handledVersion;
        try {
            const response = await fetch(root.dataset.pendingUrl, { credentials: "same-origin", cache: "no-store" });
            if (!response.ok || response.redirected) throw new Error(`Order alert request failed (${response.status}).`);
            const data = await response.json();
            if (version !== handledVersion) return;
            if (!Array.isArray(data.pending_ids) || !data.pending_ids.every(Number.isSafeInteger) ||
                !Array.isArray(data.sound_ids) ||
                !data.sound_ids.every(id => Number.isSafeInteger(id) && data.pending_ids.includes(id)) ||
                (data.next_order && (!data.pending_ids.includes(data.next_order.id) || !Array.isArray(data.next_order.items)))) {
                throw new Error("Order alert response was invalid.");
            }
            const currentIds = new Set(data.pending_ids);
            window.HotelOrderSound.update(data.sound_ids);
            if (lastAcceptedId && !currentIds.has(lastAcceptedId)) lastAcceptedId = null;
            if (previousIds && [...currentIds].some(id => !previousIds.has(id))) dismissedId = null;
            previousIds = currentIds;
            count.textContent = `(${currentIds.size})`;
            trigger.hidden = currentIds.size === 0;
            status.hidden = true;

            if (!acceptedOrder && currentOrder && !currentIds.has(currentOrder.id)) closeDialog();
            if (!data.next_order) {
                currentOrder = null;
                return;
            }
            renderOrder(data.next_order);
            const viewingOrder = window.location.pathname === new URL(currentOrder.detail_url, window.location.origin).pathname;
            if (!acceptedOrder && currentOrder.id !== dismissedId && !viewingOrder) openDialog();
        } catch (exception) {
            console.error("Could not check for new orders.", exception);
            showError("Could not check for new orders. Check your connection or sign in again.");
        } finally {
            checking = false;
        }
    }

    document.addEventListener("submit", async (event) => {
        const submittedForm = event.target;
        if (!submittedForm.matches(".js-accept-order")) return;
        event.preventDefault();
        const button = submittedForm.querySelector("button");
        if (button.disabled) return;
        const acceptUrl = submittedForm.action;
        button.disabled = true;
        error.hidden = true;
        let printWindow = null;
        let receiptOpened = false;
        let accepted = false;
        // Reserve the tab during the user gesture, before awaiting the acceptance response.
        printWindow = window.HotelPrinting.reserveReceiptWindow();
        try {
            const response = await fetch(acceptUrl, {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "Accept": "application/json",
                    "X-CSRFToken": submittedForm.querySelector("[name=csrfmiddlewaretoken]").value,
                },
            });
            if (response.status === 409) {
                await refresh();
                showError("This order was already handled by another staff member. Refresh the page.");
            } else if (!response.ok || response.redirected) {
                throw new Error(`Accept request failed (${response.status}).`);
            } else {
                const result = await response.json();
                if (!result.accepted || !result.order || !Number.isSafeInteger(result.order.id) ||
                    result.order.id <= 0) throw new Error("Accept response was invalid.");
                accepted = true;
                handledVersion++;
                const alarmWarning = window.HotelPrinting.notifyOrderHandled(result.order.id);
                updateAcceptedOrder(result.order, submittedForm);
                if (currentOrder && currentOrder.id === result.order.id) {
                    currentOrder = null;
                }
                showAccepted(result.order);
                if (printWindow && !printWindow.closed) {
                    printWindow.location.replace(window.HotelPrinting.receiptUrl(result.order.print_url, true));
                    receiptOpened = true;
                    summary.textContent = "Receipt opened on this device. Check the printer before retrying.";
                    dismiss();
                } else {
                    error.textContent = "Order accepted, but the receipt window was blocked or closed. Use Print order to retry.";
                    error.hidden = false;
                }
                await refresh();
                if (alarmWarning) showError(alarmWarning);
            }
        } catch (exception) {
            console.error("Order acceptance or print preparation failed.", exception);
            const message = accepted
                ? "Order accepted, but printing could not start. Open the order receipt to retry."
                : "Could not confirm acceptance. Check the order status and connection before trying again.";
            if (dialog.hasAttribute("open")) {
                error.textContent = message;
                error.hidden = false;
            } else {
                showError(message);
            }
        } finally {
            if (printWindow && !receiptOpened && !printWindow.closed) printWindow.close();
            button.disabled = false;
        }
    });

    refresh();
    document.addEventListener("visibilitychange", () => {
        if (!document.hidden) refresh();
    });
    setInterval(refresh, 1000);
});
