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
revisit an alert dismissed with **Later**. Open pages check every second, with
no overlapping requests, and refresh when brought back to the foreground.
This reduces detection delay from up to five seconds to about one second plus
server/network time; it is not instant push. Once accepted, other devices close its popup on their
next check. Mobile browsers may suspend background tabs, so alerts do not
work reliably when the page or browser is closed or the device is asleep.
There are no Enable/Mute sound buttons in the popup or page. Sound unlocks on a
normal tap, click or key press on each open admin/dashboard page. When browsers
allow autoplay, a new arrival can unlock it automatically. A newly detected
pending customer order rings an original repeating chime melody for 10 seconds;
repeated polling of the same order does not restart it. Unlocking audio with
pending orders also rings. A new arrival during an alarm restarts its 10-second
window.
Acceptance stops that order's alarm immediately; successful QZ submission does
the same, including other open tabs in this browser via BroadcastChannel.
Failed print requests do not silence the alarm, and submission does not confirm
physical printing. Sound stays enabled for new orders. Successful submission is
recorded on the server: other signed-in devices stop after their next
pending-order check (every second), for both acceptance and QZ printing.
Printing does not change the order or payment status, or remove visual pending
alerts. If synchronization fails, the receipt offers a separate alarm-sync retry
that never prints again. If several orders are
ringing, the alarm continues for those still unhandled.
Browsers require a user gesture, and mobile background suspension or silent/
volume settings can prevent audible playback. The site cannot override device
volume, autoplay restrictions or a closed browser. Audio failures display a
retry message; visual alerts continue. Separate open tabs/devices can each ring.
This is not a background push service. Pending orders are shown when staff
return. If the check fails, the page displays an error.

Staff with order-change permission can **Accept** a new order, changing it to
Confirmed. Acceptance always opens a receipt tab and requests printing on
the accepting device only: QZ on Windows or RawBT on Android. Old preferences
that disabled automatic acceptance printing are ignored. There is no Print
action in the pending popup or new-order detail actions. If the receipt window
is blocked, acceptance still stops the alarm and an explicit retry link appears.
Accepted orders remain accessible under Orders.
An order already handled by someone else is not changed. Staff with order-view
permission can print without changing the order.

### Counter orders and KOT

Open **Counter orders + KOT** on the admin home or hamburger menu. Staff need
`customer.add_order`, `customer.change_order`, and `customer.view_order`.
The standard order-add form stays disabled; the counter screen validates
current menu availability, prices and quantities and computes totals server-side.

Select dishes with category/search buttons and adjust quantities. Selected
dishes appear immediately in the ticket with the total. Counter fulfillment
is always **Takeaway**.
Counter delivery, table billing, room/table management, and the open-table/add-batch/finish
workflow have been removed from admin. Existing table orders, item snapshots
and kitchen batches remain in history and can still be reprinted; they are
not deleted or automatically marked completed.

The compact ticket has three payment choices: **Unpaid / Cash** (default),
**Paid / Cash**, and **Paid / UPI**, followed by one **Print** button. It saves
the order and opens the receipt for direct QZ printing. Customer, phone, token
and kitchen-note fields are no longer shown in counter ordering; new simplified
orders leave them blank. New and existing
online orders default to Unpaid; acceptance or printing never marks them paid.
Staff can update payment status/method in saved order details. Optionally enter
a token number there; it is omitted if blank. Set the
hotel GSTIN later under **Hotel details**; it starts blank and is printed only
when entered. No gas charge or other new fee is added.

Counter orders never save delivery details or charges. The customer website
checkout still supports delivery/takeaway and keeps its existing customer/contact
and Google Maps delivery-quote requirements. Existing delivery orders retain
their address, delivery cost and location QR on printed bills.

**Takeaway** uses **Print** to save and print immediately
with the counter/customer printer settings; they do not occupy a table.
Staff creators and payment edits are recorded in admin history.
Counter orders remain in Orders, history and reports, not the pending-order
acceptance queue. Historical kitchen KOTs retain their separate QZ queue settings.

If a connection failure leaves saving uncertain, retry **without refreshing or
changing the order**. The same request cannot create another order; an already
saved request will not automatically print a second bill. A failed/blocked print
does not undo the order: use **Print bill / retry** or **Print order** in saved order
details, without saving again. Check the printer before explicit reprints.
The physical-printer limitations and required helper setup below also apply to KOTs.

### Thermal receipts (fixed 80 mm)

The receipt has the reference-style centered hotel/address/GSTIN header,
Paid/Unpaid heading, date/time, fulfillment, cashier (when known), Bill No.,
optional token, numbered item/quantity/price/amount columns, total quantity,
subtotal, delivery cost, bold Grand Total, payment method and thank-you footer.
The HTML and direct ESC/POS formats use this layout for an 80 mm roll (72 mm printable width);
long names wrap and large values are retained rather than clipped. Delivery orders
also include the address and a QR code opening the customer's saved pin in
Google Maps. The QR image is generated locally by the server, without an
external QR service or Maps API request. Orders missing a pin show a warning
instead; takeaway receipts never include a location QR.

Printing uses **Windows QZ Tray** with the exact Epson queue saved
for this browser. Printer options are not shown in the admin menu or dashboard.
For initial setup or a changed printer, sign in and open
`/admin/customer/order/printer-setup/` directly. Old system/RawBT and 58 mm preferences migrate to QZ/80 mm on Windows;
the selected queue is preserved. There are no method or paper selectors on the
bill page and no system-print fallback. Print order opens the receipt with
automatic submission; reload consumes that request rather than printing again.
Manual retry uses Print receipt without resaving the order.

The ESC/POS bytes feed the paper and end with `GS V 66 0` (feed and partial cut).
The target Epson needs a supported autocutter and raw ESC/POS queue. Physical
printing, QR scannability, feed and cutting remain hardware-dependent and must
be tested on the actual printer. QZ submission is not physical acknowledgement;
there are no automatic retries. QZ security prompts remain (unsigned integration).
Android receipts automatically use **RawBT**, with the same fixed 80 mm ESC/POS
bytes and cut command. Install RawBT on the phone/tablet and configure the
connected Epson in that app (compatible Bluetooth, USB OTG or LAN connection
as supported by the phone, app and printer). The website requests a
`rawbt:base64,...` handoff; if the browser blocks automatic app opening, tap
**Open RawBT** on the receipt. Handoff is not confirmation that the app opened
or a job printed, so it does not record a successful print submission on the
server. Acceptance itself still stops the alarm on all devices.
Historical kitchen batch KOTs retain their Windows QZ queue.
RawBT is Android-only; iPhone/iPad direct printing and the system print dialog
are not supported.

Removed screen instructions are preserved in the standalone
[printer-guide.html](docs/printer-guide.html). Open it locally in a browser for
installation, queue selection, cutting and troubleshooting instructions.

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