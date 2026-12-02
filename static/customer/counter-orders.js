document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("counter-order-form");
    const error = document.getElementById("counter-error");
    const catalog = JSON.parse(document.getElementById("counter-catalog").textContent);
    const variants = new Map();
    catalog.categories.forEach(category => category.items.forEach(item => {
        if (!variants.has(item.id) || item.available) variants.set(item.id, item);
    }));
    const cart = new Map();
    let categoryId = null;
    let roomId = catalog.rooms[0]?.id;
    let saving = false;
    const type = document.getElementById("id_fulfillment");
    const table = document.getElementById("id_dining_table");
    const charge = document.getElementById("id_delivery_charge");
    const adding = Boolean(document.getElementById("id_order_id").value);
    if (adding) {
        document.getElementById("id_customer_name").readOnly = true;
        document.getElementById("id_mobile").readOnly = true;
    }
    const money = cents => `Rs. ${(cents / 100).toFixed(2)}`;
    const cents = price => Math.round(Number(price) * 100);

    function showError(message) {
        error.textContent = message;
        error.hidden = false;
        error.scrollIntoView({ block: "nearest" });
    }
    function button(text, action, pressed) {
        const element = document.createElement("button");
        element.type = "button";
        element.textContent = text;
        if (pressed !== undefined) element.setAttribute("aria-pressed", String(pressed));
        element.addEventListener("click", action);
        return element;
    }
    function renderDishes() {
        const container = document.getElementById("counter-dishes");
        const query = document.getElementById("counter-search").value.trim().toLowerCase();
        const items = categoryId === null ? [...variants.values()] : catalog.categories.find(item => item.id === categoryId).items;
        container.replaceChildren();
        items.filter(item => item.name.toLowerCase().includes(query)).forEach(item => {
            const dish = button("", () => {
                const quantity = cart.get(item.id) || 0;
                if (quantity >= 99) return showError("Maximum quantity is 99 for each portion.");
                if (!cart.has(item.id) && cart.size >= 50) return showError("Maximum 50 different portions per order.");
                cart.set(item.id, quantity + 1);
                renderCart();
            });
            dish.className = "counter-dish";
            dish.disabled = !item.available;
            const name = document.createElement("strong");
            name.textContent = item.name;
            const price = document.createElement("span");
            price.textContent = item.available ? `${money(cents(item.price))}  +` : "Out of stock";
            dish.append(name, price);
            container.appendChild(dish);
        });
        if (!container.childElementCount) container.textContent = "No matching dishes. Try another category or search.";
    }
    function renderCategories() {
        const container = document.getElementById("counter-categories");
        container.replaceChildren();
        [{ id: null, name: "All dishes" }, ...catalog.categories].forEach(category => {
            container.appendChild(button(category.name, () => {
                categoryId = category.id;
                renderCategories();
                renderDishes();
            }, categoryId === category.id));
        });
    }
    function renderRooms() {
        const container = document.getElementById("counter-rooms");
        container.replaceChildren();
        catalog.rooms.forEach(room => {
            container.appendChild(button(room.name, () => { roomId = room.id; table.value = ""; renderRooms(); }, room.id === roomId));
        });
        const tables = document.getElementById("counter-tables");
        tables.replaceChildren();
        const room = catalog.rooms.find(item => item.id === roomId);
        room?.tables.forEach(item => {
            const tableButton = button(item.open_order && !adding ? `${item.name} - Open` : item.name, () => {
                table.value = String(item.id);
                renderRooms();
            }, table.value === String(item.id));
            tableButton.disabled = Boolean(item.open_order && !adding);
            tables.appendChild(tableButton);
        });
        if (!tables.childElementCount) tables.textContent = "No active tables here. Add tables under Dining rooms / Dining tables in admin.";
    }
    function renderCart() {
        const container = document.getElementById("counter-lines");
        container.replaceChildren();
        let subtotal = 0;
        let count = 0;
        cart.forEach((quantity, identifier) => {
            const item = variants.get(identifier);
            const row = document.createElement("div");
            row.className = "counter-line";
            const label = document.createElement("div");
            const name = document.createElement("strong");
            name.textContent = item.name;
            const price = document.createElement("small");
            price.textContent = `${quantity} x ${money(cents(item.price))} = ${money(quantity * cents(item.price))}`;
            label.append(name, price);
            const controls = document.createElement("div");
            controls.className = "counter-quantity";
            const minus = button("-", () => {
                if (quantity === 1) cart.delete(identifier);
                else cart.set(identifier, quantity - 1);
                renderCart();
            });
            minus.setAttribute("aria-label", `Reduce ${item.name}`);
            const amount = document.createElement("span");
            amount.textContent = quantity;
            const plus = button("+", () => {
                if (quantity >= 99) return showError("Maximum quantity is 99 for each portion.");
                cart.set(identifier, quantity + 1);
                renderCart();
            });
            plus.setAttribute("aria-label", `Increase ${item.name}`);
            controls.append(minus, amount, plus);
            row.append(label, controls);
            container.appendChild(row);
            subtotal += quantity * cents(item.price);
            count += quantity;
        });
        if (!cart.size) container.textContent = "Your ticket is empty. Tap a dish to begin.";
        const delivery = type.value === "delivery" && charge.value ? cents(charge.value) : 0;
        document.getElementById("counter-subtotal").textContent = money(subtotal);
        document.getElementById("counter-charge").textContent = money(delivery);
        document.getElementById("counter-total").textContent = money(subtotal + delivery);
        document.getElementById("counter-item-count").textContent = count;
        document.getElementById("id_items").value = JSON.stringify([...cart].map(([id, quantity]) => ({
            id, quantity, price: variants.get(id).price,
        })));
    }
    function renderType() {
        document.querySelectorAll("[data-type]").forEach(item => item.setAttribute("aria-pressed", String(item.dataset.type === type.value)));
        document.getElementById("counter-table-section").hidden = type.value !== "dine_in";
        document.getElementById("counter-delivery").hidden = type.value !== "delivery";
        document.querySelectorAll("#counter-delivery input").forEach(input => { input.disabled = type.value !== "delivery"; });
        if (type.value !== "dine_in") table.value = "";
        document.getElementById("counter-save").textContent = type.value === "dine_in"
            ? (adding ? "Add dishes & print kitchen KOT" : "Open table & print kitchen KOT")
            : "Save order & print bill";
        renderRooms();
        renderCart();
    }
    document.querySelectorAll("[data-type]").forEach(item => {
        item.addEventListener("click", () => { type.value = item.dataset.type; renderType(); });
    });
    document.getElementById("counter-search").addEventListener("input", renderDishes);
    charge.addEventListener("input", renderCart);
    try {
        const selected = JSON.parse(document.getElementById("id_items").value || "[]");
        selected.forEach(item => {
            if (variants.has(item.id) && Number.isInteger(item.quantity) && item.quantity > 0 && item.quantity <= 99) cart.set(item.id, item.quantity);
        });
    } catch (exception) {
        console.error("Could not restore the counter order.", exception);
        showError("Could not restore the item selection. Choose the dishes again.");
    }
    const selectedRoom = catalog.rooms.find(room => room.tables.some(item => String(item.id) === table.value));
    if (selectedRoom) roomId = selectedRoom.id;
    renderCategories();
    renderDishes();
    renderRooms();
    renderType();

    form.addEventListener("submit", async event => {
        event.preventDefault();
        if (saving) return;
        if (!cart.size) return showError("Choose at least one dish.");
        if (type.value === "dine_in" && !table.value) return showError("Choose a room and table.");
        saving = true;
        form.inert = true;
        error.hidden = true;
        const save = document.getElementById("counter-save");
        save.disabled = true;
        const tab = window.HotelPrinting.reserveReceiptWindow();
        let opened = false;
        let saved = false;
        try {
            const response = await fetch(form.action || window.location.href, {
                method: "POST", credentials: "same-origin",
                headers: { Accept: "application/json" }, body: new FormData(form),
            });
            if (response.redirected) throw new Error("Sign in again before saving.");
            if (!response.headers.get("content-type")?.includes("application/json")) {
                throw new Error(`The server returned an unexpected response (${response.status}). Check your session before retrying.`);
            }
            const result = await response.json();
            if (!response.ok) throw new Error(result.error || `Save failed (${response.status}).`);
            if (typeof result.created !== "boolean" || !result.print_url || !result.detail_url || !result.number) {
                throw new Error("The saved-order response could not be verified.");
            }
            saved = true;
            document.getElementById("counter-saved-title").textContent = `Order #${result.number} ${result.table_open ? "table open" : "confirmed"} - Rs. ${result.total}`;
            const kot = window.HotelPrinting.receiptUrl(result.print_url, true);
            document.getElementById("counter-kot").href = kot;
            document.getElementById("counter-kot").textContent = result.is_table_order ? "Print this batch KOT / retry" : "Print bill / retry";
            document.getElementById("counter-detail").href = result.detail_url;
            const message = document.getElementById("counter-saved-message");
            message.textContent = result.created
                ? "Saved. If the print window does not open, use the print / retry link. Check the printer before retrying."
                : "This batch was already saved. It was not printed again automatically. Use the print / retry link only if needed.";
            form.hidden = true;
            document.getElementById("counter-saved").hidden = false;
            if (result.created && tab && !tab.closed) {
                tab.location.replace(kot);
                opened = true;
                message.textContent = result.is_table_order
                    ? "Kitchen batch KOT opened. The table stays open; add dishes or finish the bill from Open tables. Check the kitchen printer before retrying."
                    : "Bill opened using the counter printer settings. Physical printing is not confirmed; check the printer before retrying.";
            }
        } catch (exception) {
            console.error("Counter order save or KOT preparation failed.", exception);
            showError(saved ? "Order saved, but printing could not start. Use the saved print / retry link."
                : `${exception.message} If the connection failed, retry without refreshing: the same request will not create another order.`);
        } finally {
            if (tab && !opened && !tab.closed) tab.close();
            saving = false;
            form.inert = false;
            save.disabled = false;
        }
    });
});
