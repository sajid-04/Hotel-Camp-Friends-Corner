# Hotel Camp Friends Corner

A Django website for Hotel Camp Friends Corner, including the home page, menu, and account signup flow.

## Run locally

```powershell
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open `http://127.0.0.1:8000/` in a browser.

## Checkout and orders

Customers choose takeaway or delivery in the cart. Takeaway orders are
collected from the restaurant with no delivery charge; both types require
customer contact details and are identified in the order and admin views.

Delivery checkout uses Google Maps for the map, address search, reverse geocoding and
driving-distance quotes. In Google Cloud, enable Maps JavaScript API, Places
API (New), Geocoding API and Routes API and configure billing. Usage may incur
charges.

Set `GOOGLE_MAPS_BROWSER_API_KEY` to a browser key restricted to the website's
HTTP referrers and the Maps JavaScript, Places (New) and Geocoding APIs. Set
`GOOGLE_MAPS_SERVER_API_KEY` to a separate server-side key restricted to the
Routes API; do not expose this key in browser code. Apply an IP restriction
only if the hosting service has a stable outbound IP. Search results are
restricted to an area around Belagavi; customers confirm the precise pin on
the map. Google may return a nearby address rather than an exact house address.
After a customer confirms the pin, the driving distance and delivery charge
are calculated automatically. The house or building number is optional.

Submitted orders are saved in Django and shown under **Orders** in `/admin/`.
Create an admin login with `python manage.py createsuperuser`. For Render, run
that command in the service shell and configure a persistent PostgreSQL
`DATABASE_URL`; the default SQLite database on the web service's filesystem is
not durable across deploys.

## Hotel dashboard and administration

Run `python manage.py migrate` before starting the updated site. The migrations
populate the existing menu, six special dishes, hotel details and delivery
bands without changing existing orders. Sign in as staff at `/hotel-dashboard/`
for order summaries and links to `/admin/`. The dashboard requires the
`customer.view_order` permission; editing each section additionally requires
the corresponding Django admin permissions. A superuser has all permissions.
Give other staff only the model and inline permissions needed for their work.
The branded admin home shows the latest five orders to staff with order-view
permission and links to all orders and the order report. Open the top-right
hamburger menu for administration, recent actions, account settings, website
and menu. The menu shows only the sections permitted for the signed-in staff.
Menu, settings and orders use the same database as the customer-facing site.

In the admin, manage menu items and their variants, category assignments,
availability, and featured details; change hotel contact information, hours,
restaurant coordinates and the special banner; and update order statuses.
On the Menu items and Menu categories admin lists, select **Available** or
**Out of stock** and save. Unavailable dishes and sections remain visible to
customers but cannot be added from that section or purchased. A dish assigned
to another available section remains orderable there. Individual variants can
also be disabled from the item edit screen.
Order details are preserved and cannot be deleted through the admin. Featured
images use paths under the project's static files: new photos must be added to
the project and deployed, or durable media storage must be configured before
offering uploads.

Staff with order-view permission see a centered popup for pending orders on
admin pages and the hotel dashboard. Open the floating **New orders** button to
revisit an alert dismissed with **Later**. Open pages check about every five
seconds; once an order is accepted, other devices close its popup on their
next check. Mobile browsers may suspend background tabs, so alerts do not
work reliably when the page or browser is closed or the device is asleep.
This is not a background push service. Pending orders are shown when staff
return. If the check fails, the page displays an error.

Staff with order-change permission can **Accept** a new order, changing it to
Confirmed. By default, acceptance opens a receipt tab and requests printing on
the accepting device only; other devices move on without printing. Disable
**Start printing after I accept an order** in printer settings to restore the
**Print order / Print later** prompt. Accepted orders remain accessible under Orders.
An order already handled by someone else is not changed. Staff with order-view
permission can print without changing the order.

### Counter orders and KOT

Open **Counter orders + KOT** on the admin home or hamburger menu. Staff need
`customer.add_order`, `customer.change_order`, and `customer.view_order`.
The standard order-add form stays disabled; the counter screen validates
current menu availability, prices and quantities and computes totals server-side.

Select dishes with category/search buttons, adjust quantities, and choose
**Dine-in**, **Takeaway**, or **Delivery**. Customer name and phone are optional.
For dine-in, select a room and active table. Migrations create **Dine-in**,
**General**, and **Family** rooms, but no tables: add your actual tables under
**Dining rooms** or **Dining tables** in the admin hamburger. Give managers the
appropriate room/table add/change/view permissions, including table inline
permissions when editing rooms. Refresh the counter menu after adding tables.
Inactive rooms/tables cannot be selected; saved orders retain their original
room/table label if those names later change.

Counter delivery requires an address and a manager-entered nonnegative charge
(enter `0` for free delivery). This screen does not request Google Maps distance
quotes. Optional coordinates must both be supplied to print the location QR.
The online checkout still supports only delivery/takeaway and keeps its existing
customer/contact and delivery-quote requirements.

For **dine-in**, **Open table & print kitchen KOT** starts an open table bill
and saves its first kitchen batch. Open **Open table orders** from the admin
home, hamburger or counter page to see current dishes and running totals.
**Add dishes** adds only a new batch to that same order, at current menu prices;
previous batches retain their original quantities/prices. Each batch has its own
KOT and notes, and reprinting a batch never sends older dishes again. A table
can have only one open bill. Occupied tables are disabled on new orders.

**Finish & print bill** asks for confirmation, marks the order Completed,
releases the table and opens the combined final bill on the counter printer.
Printing an open table's final bill is blocked; use the finish action first.
Finishing is idempotent and a repeat finish does not automatically print again.
Closed orders reject new batches. Use the saved final-bill link to explicitly
retry printing without reopening the table. Individual batch reprints remain
available in order details after closing. Status for these new dine-in orders
is managed by this workflow, not the ordinary admin status field.

**Takeaway / delivery** use **Save order & print bill** to print immediately
with the counter/customer printer settings; they do not occupy a table.
The KOT includes hotel, order/time, batch, room/table, only that batch's dishes,
quantities, prices, subtotal, total and kitchen notes. Final bills combine all
saved batches. Staff creators and additions/finishing are recorded in admin
history. Orders remain in Orders, counter history and reports, not the
pending-order acceptance queue. Existing orders made before the open-table
migration stay in history and are not automatically reopened as table tabs.

#### Kitchen LAN printer and counter printer

On the hotel Windows computer, install both printers as Windows queues: the
kitchen queue points to the LAN printer, and the counter queue to its local or
network printer. Verify both support raw ESC/POS and run their driver test pages.
Start QZ Tray and open the admin printer settings. **Find printers** lists queues
without printing. Select the **Counter printer queue name** and separate
**Kitchen LAN printer queue name**, and set each paper width.

Dine-in batch KOTs always use the selected kitchen queue through QZ; no kitchen
queue or connection means an explicit error, never a counter/default-printer
fallback. Final bills use the existing counter method (system/RawBT/QZ).
These settings are per browser. QZ on the hotel computer submits the job, not
Render. Other phones/tablets cannot automatically use that computer as a print
server: save the batch there and open its KOT on the QZ-equipped hotel computer
to print. There is no background LAN spooler or unattended print agent.

If a connection failure leaves saving uncertain, retry **without refreshing or
changing the order**. The same request cannot create another order; an already
saved request will not automatically print a second KOT. A failed/blocked print
does not undo the order: use **Print KOT / retry** or **Print KOT** in saved order
details, without saving again. Check the printer before explicit reprints.
The physical-printer limitations and required helper setup below also apply to KOTs.

### Thermal receipts (58 mm / 80 mm)

The receipt page has a compact black-and-white layout with the hotel name, order
items and quantities, subtotal, delivery cost and final total. Delivery orders
also include the address and a QR code opening the customer's saved pin in
Google Maps. The QR image is generated locally by the server, without an
external QR service or Maps API request. Orders missing a pin show a warning
instead; takeaway receipts never include a location QR.

Choose **Print order**, select **58 mm** or **80 mm**, then **Print receipt**.
Choose the thermal printer in the system dialog. In its driver/settings select
the matching roll width, 100% scale, no headers/footers and roll/receipt paper.
The receipt uses 48 mm / 72 mm printable content widths respectively. Actual
paper length, feed and cutter behavior are controlled by the printer driver;
use its roll-paper/shortest-page settings rather than A4.

- **Windows USB:** install the driver for the exact Epson model, connect the
  printer, and confirm a Windows test page works before choosing it in the
  browser print dialog.
- **Windows Bluetooth:** requires a model and driver supporting Bluetooth
  printing. Pairing alone is not sufficient.
- **Android:** requires a print service supporting the exact printer and
  USB/Bluetooth transport. Some Epson POS models work only with their vendor
  SDK/app, not Android's system print dialog. If the printer is not listed,
  this browser workflow cannot send to it.

#### Device-specific printing and Android RawBT

Open the admin hamburger's **Receipt printing on this device** section, the
dashboard's **Printer settings**, or settings on the receipt page. Choose a
method, paper width and whether acceptance should start printing. Preferences
are saved in this browser, not shared across devices. Clearing browser storage
resets them to system printing, 58 mm and automatic initiation enabled.

For Android USB/OTG or Bluetooth, install
[RawBT](https://play.google.com/store/apps/details?id=ru.a402d.rawbtprinter),
configure the connection there, and run its test print before selecting
**RawBT app** in the website. Licensing/printout notices are controlled by
RawBT. Bluetooth requires a Bluetooth-capable printer; the website cannot
add that hardware. This supports compatible ESC/POS receipt printers, not
every Epson model or Android device.

The site generates ESC/POS text and QR graphics and hands the bytes to the
installed app using its documented `rawbt:base64,` URI scheme
([vendor example](https://github.com/402d/DemoRawBtPrinter/blob/master/app/src/main/java/ru/a402d/demorawbt/MainActivity.java)).
No receipt is sent to an external print server. Direct text uses PC858 and
`Rs.` amounts. Unsupported scripts/control characters produce an explicit
error: select system printing to retain all characters. QR graphics use
24-dot ESC `*` bands. No automatic cutter command is sent.

Automatic means **initiate** the print dialog/app after acceptance, not
guaranteed silent printing. Browser/app permissions may require a tap. The
receipt provides a RawBT handoff link if automatic launch is blocked. A blocked
receipt popup leaves the accepted-order prompt with a manual retry link.
Reopening/reloading the receipt does not automatically resubmit a consumed
automatic print request. Only explicit retries can send another request.

There is no physical-printer acknowledgement or automatic retry queue. Check
the app/printer before retrying to avoid duplicate receipts. Printing failures
never undo order acceptance. Actual USB/Bluetooth transport, physical QR
scannability, paper feed and printing must be tested on the target hardware.
#### Windows direct printing with QZ Tray

The **QZ Tray direct print** method bypasses the Windows/browser print dialog.
It requires local setup; selecting it cannot install software or connect an
unconfigured printer:

1. Connect the Epson thermal printer to the Windows laptop by USB.
2. Install the exact model's Epson Windows driver and verify a Windows test page.
   The installed queue must support raw ESC/POS printing (Epson TM-series
   drivers commonly support raw alongside normal printing).
3. Install and start [QZ Tray](https://qz.io/download/) on that laptop.
4. In the admin hamburger's printer settings choose **QZ Tray direct print**,
   select the roll width, click **Find printers**, and choose the exact Epson
   queue. Do not select an office/label printer: these receipts contain ESC/POS.
5. Leave automatic initiation enabled to send the receipt after acceptance.
   Manual printing uses the same saved method and queue.

The connector uses a secure WebSocket to QZ on localhost. No printer is chosen
by fuzzy matching or assumed from the Windows default. A missing bridge, missing
printer or rejected job shows an error; it never silently falls back to the
system dialog or another printer. QZ submission is not confirmation of physical
printing. No automatic retries are performed.

QZ's connection/request security prompts are retained. This integration is
unsigned; **silent printing is not enabled**. Suppressing QZ's prompts requires
[trusted certificate and message-signing configuration](https://qz.io/docs/signing)
and may require a QZ license/certificate purchase or administrator-managed trust.
No private signing keys are included in this repository or sent to the browser.
Android uses RawBT instead; QZ Tray is a desktop helper.

The unmodified QZ JavaScript connector 2.2.5 and upstream license are vendored
under `static/customer/vendor/qz-tray/`; no CDN script runs on admin pages.
Source: [qzind/tray](https://github.com/qzind/tray/tree/f953628b2068c308212cf2d426e3711fe56937d4).
The npm `qz-tray@2.2.5` archive was verified against its registry SHA-512:
`ZPdjFLX1K9j+9v49ertN/QABBhPjUQLQSAQLkSWBrkHLpSv7/rTLLx0NcNMAquCq+WV7Ep4Aw00NJOXMQuMXOA==`.
Preserve the LGPL-2.1 license and notices when updating or distributing it.
Run the focused connector tests with `node --test customer/printing.test.cjs`
when Node.js is available.

Delivery bands specify the inclusive maximum driving distance and charge.
Distances beyond the last band use the separate beyond-band charge; the optional
maximum distance limits delivery coverage. The seeded bands and beyond charge
preserve the existing temporary rates and must be reviewed by the hotel before
production. Takeaway has no delivery charge. Customers must review changed
menu prices or delivery quotes before ordering.

Dashboard date filters use India time. Non-cancelled order value includes
delivery charges and unpaid orders, so it is not confirmed revenue.

## Deploy free on Render

1. Create a GitHub repository named `Hotel-Camp-Friends-Corner` and push this project.
2. In Render, choose **New +** and **Blueprint**, then select the GitHub repository.
3. Render reads `render.yaml`, installs dependencies, collects static files, runs migrations, and starts the Django server.
4. Add `GOOGLE_MAPS_BROWSER_API_KEY`, `GOOGLE_MAPS_SERVER_API_KEY`, and a persistent PostgreSQL `DATABASE_URL` in the Render environment. Keep the generated `SECRET_KEY` private. The deployed site will be available at:
   `https://hotel-camp-friends-corner.onrender.com`

The free web service may sleep when idle.