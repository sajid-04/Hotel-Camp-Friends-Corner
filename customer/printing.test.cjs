const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

const source = readFileSync(join(__dirname, "..", "static", "customer", "printing.js"), "utf8");

function setup(printers, rejectPrint = false, preferences = {}, userAgent = "Windows") {
    const calls = [];
    const notifications = [];
    const context = {
        console,
        navigator: { userAgent },
        BroadcastChannel: class {
            postMessage(data) { notifications.push(data.orderId); }
            close() {}
        },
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
    return { printing: context.HotelPrinting, calls, notifications, context };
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

test("kitchen batches and counter bills route to separate exact queues on fixed 80 mm rolls", async () => {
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
    assert.equal(printing.getSettings().paper, "80");
});

test("missing kitchen setup or queue never falls back to the counter printer", async () => {
    for (const preferences of [{}, {kitchenPrinter: "Offline kitchen"}]) {
        const {printing, calls} = setup(["EPSON TM-T82III"], false, preferences);
        await assert.rejects(printing.printQz("AA==", printing.getSettings("kitchen")), /kitchen LAN printer|not installed/);
        assert.equal(calls.length, 0);
    }
});

function receiptSetup(rejectPrint = false, rejectSync = false, method = "qz") {
    const callbacks = {};
    const requests = [];
    const prints = [];
    const handled = [];
    const syncRequests = [];
    const handoffs = [];
    const controls = {};
    const context = {
        console: {error() {}}, URL, URLSearchParams,
        document: {
            addEventListener: (name, callback) => { callbacks[name] = callback; },
            getElementById: id => controls[id] || (controls[id] = {
                action:"/print-submitted/",
                querySelector:() => ({value:"csrf"}),
                addEventListener(name, callback) { this[name] = callback; },
                removeAttribute(name) { delete this[name]; },
                click() { handoffs.push(this.href); },
            }),
            body: { dataset: {printTarget:"kitchen", orderId:"5"}, classList: { toggle() {} } },
        },
        location: { href: "https://hotel.example/admin/customer/order/5/kot/?autoprint=1" },
        history: { replaceState: (state, title, url) => { context.location.href = url.href; } },
        addEventListener() {},
        HotelPrinting: {
            getSettings: target => {
                assert.equal(target, "kitchen");
                return { method, paper: "80" };
            },
            printQz: async data => {
                prints.push(data);
                if (rejectPrint) throw new Error("QZ request denied");
            },
            notifyOrderHandled: id => { handled.push(id); return ""; },
        },
        fetch: async (url, options) => {
            if (options.method === "POST") {
                syncRequests.push({url, options});
                return {ok:!rejectSync, status:rejectSync ? 503 : 200,
                    json:async () => ({submitted:true, order_id:5})};
            }
            requests.push(url.href);
            return { ok: true, headers:{get:()=> "application/json"}, json: async () => ({ data: "S0lUQ0hFTg==" }) };
        },
    };
    context.window = context;
    const receiptSource = readFileSync(join(__dirname, "..", "static", "customer", "receipt-print.js"), "utf8");
    vm.runInNewContext(receiptSource, context);
    return {callbacks, requests, prints, handled, controls, context, syncRequests, handoffs,
        allowSync:() => { rejectSync = false; }};
}

test("KOT direct printing retains the kitchen endpoint and consumes automatic printing before reload", async () => {
    const {callbacks, requests, prints, handled, context, syncRequests} = receiptSetup();
    callbacks.DOMContentLoaded();
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(prints, ["S0lUQ0hFTg=="]);
    assert.deepEqual(handled, [5]);
    assert.equal(syncRequests.length, 1);
    assert.equal(syncRequests[0].url, "/print-submitted/");
    assert.equal(syncRequests[0].options.headers["X-CSRFToken"], "csrf");
    assert.equal(new URL(requests[0]).pathname, "/admin/customer/order/5/kot/");
    assert.equal(new URL(requests[0]).searchParams.get("format"), "escpos");
    assert.equal(new URL(requests[0]).searchParams.get("paper"), "80");
    assert.equal(new URL(context.location.href).searchParams.has("autoprint"), false);
    callbacks.DOMContentLoaded();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(prints.length, 1);
});

test("Android chooses RawBT without a Windows queue and keeps fixed 80 mm and automatic acceptance", () => {
    const {printing} = setup([], false, {method:"qz",paper:"58",automatic:false}, "Android");
    assert.equal(printing.getSettings().method, "rawbt");
    assert.equal(printing.getSettings().paper, "80");
    assert.equal(printing.getSettings().automatic, true);
    assert.equal(printing.getSettings("kitchen").method, "qz");
});

test("Android receipt handoff preserves raw bytes, requests the app once and does not claim printing succeeded", async () => {
    const {callbacks, handoffs, requests, prints, handled, syncRequests, controls, context} = receiptSetup(false, false, "rawbt");
    callbacks.DOMContentLoaded();
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(handoffs, ["rawbt:base64,S0lUQ0hFTg=="]);
    assert.equal(new URL(requests[0]).searchParams.get("paper"), "80");
    assert.deepEqual(prints, []);
    assert.deepEqual(handled, []);
    assert.deepEqual(syncRequests, []);
    assert.equal(controls["rawbt-handoff"].hidden, false);
    assert.match(controls["print-status"].textContent, /cannot confirm app opening/);
    assert.equal(new URL(context.location.href).searchParams.has("autoprint"), false);
    callbacks.DOMContentLoaded();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(handoffs.length, 1);
});

test("invalid Android receipt data never opens the app", async () => {
    const {callbacks, context, handoffs, controls} = receiptSetup(false, false, "rawbt");
    context.fetch = async () => ({ok:true, headers:{get:() => "application/json"},
        json:async () => ({data:"not base64!"})});
    callbacks.DOMContentLoaded();
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(handoffs, []);
    assert.match(controls["print-error"].textContent, /invalid/);
    assert.equal(controls["rawbt-handoff"].hidden, true);
});

test("a failed print does not acknowledge or silence the order alarm", async () => {
    const {callbacks, handled, controls, syncRequests} = receiptSetup(true);
    callbacks.DOMContentLoaded();
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(handled, []);
    assert.deepEqual(syncRequests, []);
    assert.match(controls["print-error"].textContent, /QZ request denied/);
});

test("failed alarm synchronization can be retried without reprinting the saved receipt", async () => {
    const {callbacks, controls, prints, syncRequests, allowSync} = receiptSetup(false, true);
    callbacks.DOMContentLoaded();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(prints.length, 1);
    assert.equal(controls["retry-alarm-sync"].hidden, false);
    assert.match(controls["print-error"].textContent, /Print submitted/);
    allowSync();
    await controls["retry-alarm-sync"].click();
    assert.equal(prints.length, 1);
    assert.equal(syncRequests.length, 2);
    assert.equal(controls["retry-alarm-sync"].hidden, true);
    assert.equal(controls["print-error"].hidden, true);
});

test("handled orders notify the local alarm and other tabs without another print request", () => {
    const {printing, notifications, calls, context} = setup([]);
    const local = [];
    context.HotelOrderSound = {acknowledge:id => local.push(id)};
    assert.equal(printing.notifyOrderHandled(5), "");
    assert.deepEqual(local, [5]);
    assert.deepEqual(notifications, [5]);
    assert.deepEqual(calls, []);
    context.BroadcastChannel = undefined;
    context.console = {error() {}};
    assert.match(printing.notifyOrderHandled(6), /Could not stop alarms in other tabs/);
    assert.deepEqual(local, [5, 6]);
});

function alertSetup(accepted = true, blockedWindow = false) {
        const callbacks = {};
        const handled = [];
        const navigations = [];
        const timers = [];
        const closed = [];
        const soundUpdates = [];
        let reserved = 0;
        const elements = {};
        const element = id => elements[id] || (elements[id] = {
            dataset: {pendingUrl:"/pending/"},
            addEventListener() {}, hasAttribute:() => false,
            showModal() {}, focus() {},
        });
        const button = {};
        const submittedForm = {
            action: "/accept/",
            matches:() => true,
            querySelector: selector => selector === "button" ? button : {value:"csrf"},
        };
        const context = {
            console: {error() {}}, URL,
            location: {pathname:"/admin/", origin:"https://hotel.example"},
            document: {
                addEventListener: (name, callback) => { callbacks[name] = callback; },
                getElementById: element,
                querySelectorAll:() => [],
                querySelector:() => null,
            },
            HotelOrderSound: {update:ids => soundUpdates.push([...ids])},
            HotelPrinting: {
                getSettings:() => ({automatic:false}),
                reserveReceiptWindow:() => {
                    reserved++;
                    if (blockedWindow) return null;
                    return {closed:false, location:{replace:url => {
                        assert.deepEqual(handled, [1]);
                        navigations.push(url);
                    }}, close:() => closed.push(true)};
                },
                notifyOrderHandled: id => { handled.push(id); return ""; },
                receiptUrl: (url, automatic) => {
                    assert.equal(automatic, true);
                    return `${url}?autoprint=1`;
                },
            },
            setInterval(callback, delay) { timers.push({callback, delay}); },
            fetch: async url => url === "/pending/"
                ? {ok:true, json:async () => ({pending_ids:[], sound_ids:[], next_order:null})}
                : {ok:accepted, status:accepted ? 200 : 500, json:async () => ({
                    accepted:true, order:{id:1, number:"TEST", print_url:"/print/"},
                })},
        };
        context.window = context;
        vm.runInNewContext(readFileSync(join(__dirname, "..", "static", "customer", "order-alerts.js"), "utf8"), context);
        callbacks.DOMContentLoaded();
        return {callbacks, handled, navigations, timers, closed, button, submittedForm,
            element, context, soundUpdates, reserved:() => reserved};
}

test("acceptance acknowledges the order only after a successful server response", async () => {
    for (const accepted of [true, false]) {
        const {callbacks, handled, navigations, timers, closed, button, submittedForm, element, reserved} = alertSetup(accepted);
        await new Promise(resolve => setImmediate(resolve));
        await callbacks.submit({target:submittedForm, preventDefault() {}});
        assert.deepEqual(handled, accepted ? [1] : []);
        assert.equal(reserved(), 1);
        assert.deepEqual(navigations, accepted ? ["/print/?autoprint=1"] : []);
        assert.equal(closed.length, accepted ? 0 : 1);
        assert.equal(timers[0].delay, 1000);
        assert.equal(button.disabled, false);
        if (!accepted) assert.match(element("hotel-order-alert-status").textContent, /Could not confirm acceptance/);
    }
});

test("blocked automatic printing still stops the accepted order alarm and exposes a retry", async () => {
    const {callbacks, handled, element, submittedForm, navigations} = alertSetup(true, true);
    await new Promise(resolve => setImmediate(resolve));
    await callbacks.submit({target:submittedForm, preventDefault() {}});
    assert.deepEqual(handled, [1]);
    assert.deepEqual(navigations, []);
    assert.equal(element("order-dialog-error").hidden, false);
    assert.match(element("order-dialog-error").textContent, /Order accepted.*blocked/);
    assert.equal(element("order-accepted-print").href, "/print/?autoprint=1");
});

test("accepting while a poll is in flight ignores its stale alarm and prevents double submission", async () => {
    const {callbacks, handled, context, timers, submittedForm, reserved, navigations, soundUpdates} = alertSetup();
    await new Promise(resolve => setImmediate(resolve));
    let releasePoll;
    let releaseAccept;
    context.fetch = url => url === "/pending/"
        ? new Promise(resolve => { releasePoll = () => resolve({ok:true,
            json:async () => ({pending_ids:[1],sound_ids:[1],next_order:null})}); })
        : new Promise(resolve => { releaseAccept = () => resolve({ok:true,status:200,
            json:async () => ({accepted:true,order:{id:1,number:"TEST",print_url:"/print/"}})}); });
    const poll = timers[0].callback();
    const submit = callbacks.submit({target:submittedForm, preventDefault() {}});
    await callbacks.submit({target:submittedForm, preventDefault() {}});
    assert.equal(reserved(), 1);
    releaseAccept();
    await submit;
    releasePoll();
    await poll;
    assert.deepEqual(handled, [1]);
    assert.deepEqual(navigations, ["/print/?autoprint=1"]);
    assert.deepEqual(soundUpdates, [[]]);
});

test("old system and 58 mm preferences migrate to direct QZ and 80 mm without losing the selected queue", () => {
    const {printing} = setup(["EPSON TM-T82III"], false, {method:"system",paper:"58",automatic:false});
    assert.equal(printing.getSettings().method, "qz");
    assert.equal(printing.getSettings().paper, "80");
    assert.equal(printing.getSettings().printer, "EPSON TM-T82III");
    assert.equal(printing.getSettings().automatic, true);
});

function soundSetup(blocked = false, autoplay = false) {
    const callbacks = {};
    const timers = [];
    const oscillators = [];
    let interacted = false;
    const resumes = [];
    const messages = [{textContent:""}];
    let receiveHandled;
    class Audio {
        constructor() { this.currentTime = 40; this.state = "suspended"; }
        addEventListener() {}
        async resume() {
            if (!blocked && !autoplay && !interacted) {
                return new Promise(resolve => resumes.push(resolve));
            }
            this.state = blocked ? "suspended" : "running";
            resumes.splice(0).forEach(resolve => resolve());
        }
        createGain() { return {
            gain: {setValueAtTime() {}, linearRampToValueAtTime() {}},
            connect() {}, disconnect() {},
        }; }
        createOscillator() {
            const oscillator = {
                frequency:{
                    notes:[],
                    setValueAtTime(value, time) { this.notes.push({value, time}); },
                }, starts:[], stops:[],
                connect() {}, disconnect() {},
                start(time) { this.starts.push(time); },
                stop(time) { this.stops.push(time); },
            };
            oscillators.push(oscillator);
            return oscillator;
        }
    }
    const context = {
        console:{error() {}}, AudioContext:Audio,
        BroadcastChannel: class {
            addEventListener(name, callback) { receiveHandled = callback; }
            close() {}
        },
        document:{
            querySelectorAll: () => messages,
            addEventListener: (name, callback) => { callbacks[name] = callback; },
        },
        addEventListener() {},
        setTimeout(callback, delay) { timers.push({callback, delay}); return timers.length; },
        clearTimeout() {},
    };
    context.window = context;
    vm.runInNewContext(readFileSync(join(__dirname, "..", "static", "customer", "order-sound.js"), "utf8"), context);
    callbacks.DOMContentLoaded();
    return {sound:context.HotelOrderSound, messages, timers, oscillators,
        interact:async () => { interacted = true; await callbacks.pointerdown(); },
        receiveHandled: id => receiveHandled({data:{orderId:id}})};
}

test("new customer orders ring for exactly ten seconds without repeated-poll alarms", async () => {
    const {sound, interact, timers, oscillators} = soundSetup();
    sound.update([]);
    await interact();
    sound.update([1]);
    assert.equal(oscillators.length, 2);
    oscillators.forEach(node => assert.equal(node.stops[0] - node.starts[0], 10));
    assert.equal(timers[0].delay, 10000);
    const notes = oscillators[0].frequency.notes;
    assert.equal(notes.length, 40);
    assert.ok(new Set(notes.map(note => note.value)).size > 2);
    assert.deepEqual(notes.slice(0, 8).map(note => note.value), notes.slice(8, 16).map(note => note.value));
    assert.equal(notes[0].time, oscillators[0].starts[0]);
    assert.ok(notes.at(-1).time + 0.24 <= oscillators[0].stops[0]);
    oscillators[1].frequency.notes.forEach((note, index) => {
        assert.equal(note.value, notes[index].value * 2);
        assert.equal(note.time, notes[index].time);
    });
    sound.update([1]);
    assert.equal(oscillators.length, 2);
    timers[0].callback();
    sound.update([1, 2]);
    assert.equal(oscillators.length, 4);
    assert.equal(timers[1].delay, 10000);
});

test("normal page interaction unlocks sound without a button or repeated-click alarms", async () => {
    const {sound, interact, oscillators, messages} = soundSetup();
    sound.update([1]);
    assert.equal(oscillators.length, 0);
    assert.match(messages[0].textContent, /Browser needs a tap/);
    await interact();
    assert.equal(oscillators.length, 2);
    await interact();
    assert.equal(oscillators[0].stops.length, 1);
    sound.acknowledge(1);
    assert.equal(oscillators[0].stops.length, 2);
    assert.equal(messages[0].hidden, true);
    sound.update([1,2]);
    assert.equal(oscillators.length, 4);
});

test("blocked browser audio reports an enable error instead of claiming an alarm played", async () => {
    const {sound, interact, oscillators, messages} = soundSetup(true);
    await interact();
    sound.update([]);
    assert.match(messages[0].textContent, /could not be enabled/);
    assert.equal(oscillators.length, 0);
});

test("accepting or printing stops the alarm but leaves sound enabled for new arrivals", async () => {
    for (const crossTab of [false, true]) {
        const {sound, interact, oscillators, messages, receiveHandled} = soundSetup();
        sound.update([1]);
        await interact();
        if (crossTab) receiveHandled(1);
        else sound.acknowledge(1);
        assert.equal(oscillators[0].stops.length, 2);
        assert.equal(messages[0].hidden, true);
        sound.update([1]);
        assert.equal(oscillators.length, 2);
        sound.update([1, 2]);
        assert.equal(oscillators.length, 4);
    }
});

test("pending-order removal stops remotely accepted orders without silencing remaining arrivals", async () => {
    const {sound, interact, oscillators, messages} = soundSetup();
    sound.update([1, 2]);
    await interact();
    sound.acknowledge(99);
    sound.acknowledge(1);
    assert.equal(oscillators[0].stops.length, 1);
    sound.update([1]);
    assert.equal(oscillators[0].stops.length, 2);
    assert.equal(messages[0].hidden, true);
    sound.update([1, 3]);
    assert.equal(oscillators.length, 4);
    sound.update([1]);
    assert.equal(oscillators[2].stops.length, 2);
});

test("new arrivals play automatically when the browser allows audio without interaction", async () => {
    const {sound, oscillators, messages} = soundSetup(false, true);
    sound.update([1]);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(oscillators.length, 2);
    assert.equal(messages[0].hidden, true);
    sound.update([1]);
    assert.equal(oscillators.length, 2);
});

test("an order handled before audio unlock does not play a stale alarm", async () => {
    const {sound, interact, oscillators} = soundSetup();
    sound.update([1]);
    sound.update([]);
    await interact();
    assert.equal(oscillators.length, 0);
    sound.update([2]);
    assert.equal(oscillators.length, 2);
});
