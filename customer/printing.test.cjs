const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

const source = readFileSync(join(__dirname, "..", "static", "customer", "printing.js"), "utf8");

function setup(printers, rejectPrint = false, preferences = {}) {
    const calls = [];
    const context = {
        console,
        navigator: { userAgent: "Windows" },
        document: {
            currentScript: { dataset: { qzSrc: "/qz-tray.js" } },
            addEventListener() {},
        },
        localStorage: {
            getItem: () => JSON.stringify({
                method: "qz", paper: "58", automatic: true, printer: "EPSON TM-T82III",
                ...preferences,
            }),
        },
        qz: {
            websocket: { isActive: () => true },
            printers: { find: async () => printers },
            configs: { create: (printer, options) => ({ printer, ...options }) },
            print: async (config, data) => {
                calls.push(JSON.parse(JSON.stringify({ config, data })));
                if (rejectPrint) throw new Error("QZ request denied");
            },
        },
    };
    context.window = context;
    vm.runInNewContext(source, context);
    return { printing: context.HotelPrinting, calls };
}

test("QZ sends the receipt bytes once to the exact selected thermal printer", async () => {
    const { printing, calls } = setup(["Office default", "EPSON TM-T82III"]);
    await printing.printQz("G0BIb3RlbAo=", printing.getSettings());
    assert.equal(calls.length, 1);
    assert.equal(calls[0].config.printer, "EPSON TM-T82III");
    assert.equal(calls[0].config.copies, 1);
    assert.deepEqual(calls[0].data, [{
        type: "raw", format: "command", flavor: "base64", data: "G0BIb3RlbAo=",
    }]);
});

test("QZ refuses a missing or merely similar queue instead of choosing another printer", async () => {
    const { printing, calls } = setup(["Office default", "EPSON TM-T82III Copy"]);
    await assert.rejects(printing.printQz("AA==", printing.getSettings()), /not installed/);
    assert.equal(calls.length, 0);
});

test("a denied QZ print is surfaced without automatic retries", async () => {
    const { printing, calls } = setup(["EPSON TM-T82III"], true);
    await assert.rejects(printing.printQz("AA==", printing.getSettings()), /QZ request denied/);
    assert.equal(calls.length, 1);
});

test("kitchen batches and counter bills route to separate exact queues and widths", async () => {
    const {printing, calls} = setup(["Kitchen LAN", "EPSON TM-T82III"], false, {
        kitchenPrinter: "Kitchen LAN", kitchenPaper: "80",
    });
    const kitchen = printing.getSettings("kitchen");
    assert.equal(kitchen.paper, "80");
    assert.equal(kitchen.method, "qz");
    await printing.printQz("AA==", kitchen);
    await printing.printQz("AQ==", printing.getSettings());
    assert.deepEqual(calls.map(call => call.config.printer), ["Kitchen LAN", "EPSON TM-T82III"]);
    assert.equal(calls[0].config.jobName, "Friends Corner kitchen KOT");
    assert.equal(printing.getSettings().paper, "58");
});

test("missing kitchen setup or queue never falls back to the counter printer", async () => {
    for (const preferences of [{}, {kitchenPrinter: "Offline kitchen"}]) {
        const {printing, calls} = setup(["EPSON TM-T82III"], false, preferences);
        await assert.rejects(printing.printQz("AA==", printing.getSettings("kitchen")), /kitchen LAN printer|not installed/);
        assert.equal(calls.length, 0);
    }
});

test("KOT direct printing retains the kitchen endpoint and consumes automatic printing before reload", async () => {
    const callbacks = {};
    const requests = [];
    const prints = [];
    const controls = {};
    const context = {
        console, URL, URLSearchParams,
        document: {
            addEventListener: (name, callback) => { callbacks[name] = callback; },
            getElementById: id => controls[id] || (controls[id] = {
                addEventListener() {}, removeAttribute() {},
            }),
            body: { dataset: {printTarget:"kitchen"}, classList: { toggle() {} } },
        },
        location: { href: "https://hotel.example/admin/customer/order/5/kot/?autoprint=1" },
        history: { replaceState: (state, title, url) => { context.location.href = url.href; } },
        addEventListener() {},
        HotelPrinting: {
            getSettings: target => {
                assert.equal(target, "kitchen");
                return { method: "qz", paper: "58" };
            },
            printQz: async data => { prints.push(data); },
        },
        fetch: async url => {
            requests.push(url.href);
            return { ok: true, json: async () => ({ data: "S0lUQ0hFTg==" }) };
        },
    };
    context.window = context;
    const receiptSource = readFileSync(join(__dirname, "..", "static", "customer", "receipt-print.js"), "utf8");
    vm.runInNewContext(receiptSource, context);
    callbacks.DOMContentLoaded();
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(prints, ["S0lUQ0hFTg=="]);
    assert.equal(new URL(requests[0]).pathname, "/admin/customer/order/5/kot/");
    assert.equal(new URL(requests[0]).searchParams.get("format"), "escpos");
    assert.equal(new URL(context.location.href).searchParams.has("autoprint"), false);
    callbacks.DOMContentLoaded();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(prints.length, 1);
});
