import textwrap
from zoneinfo import ZoneInfo

import qrcode
from django.utils import timezone

from .models import Order


def delivery_location_url(order):
    if order.fulfillment != Order.Fulfillment.DELIVERY or order.latitude is None or order.longitude is None:
        return None
    return f"https://www.google.com/maps/search/?api=1&query={order.latitude},{order.longitude}"


def escpos_receipt(order, paper, kot=False, batch=None):
    columns = 32 if paper == "58" else 48
    result = bytearray(b"\x1b@\x1bt\x13")

    def line(text=""):
        # Reject unsupported characters rather than silently corrupting a customer's address.
        if any(ord(character) < 32 or ord(character) == 127 for character in text):
            raise ValueError("Receipt text contains unsupported control characters.")
        result.extend((text + "\n").encode("cp858"))

    def wrapped(text):
        for part in str(text).splitlines():
            for segment in textwrap.wrap(part, columns, replace_whitespace=True):
                line(segment)

    def amount(label, value):
        price = f"Rs. {value:.2f}"
        if len(label) + len(price) + 1 > columns:
            wrapped(label)
            line(price.rjust(columns))
        else:
            line(label + price.rjust(columns - len(label)))

    result.extend(b"\x1ba\x01\x1bE\x01")
    line("Hotel Camp Friends Corner")
    if kot:
        line("KITCHEN ORDER TICKET")
    result.extend(b"\x1bE\x00")
    line(f"Order #{order.order_number}")
    if batch:
        wrapped(f"Batch #{batch.pk} - NEW ITEMS ONLY")
    line(timezone.localtime(batch.created_at if batch else order.created_at, ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y %H:%M IST"))
    line(order.get_fulfillment_display().upper())
    result.extend(b"\x1ba\x00")
    line("-" * columns)
    if order.table_label:
        wrapped(order.table_label)
    if order.customer_name:
        wrapped(order.customer_name)
    if order.mobile:
        wrapped(f"Phone: {order.mobile}")
    notes = batch.kitchen_notes if batch else order.kitchen_notes
    if kot and notes:
        result.extend(b"\x1bE\x01")
        wrapped(f"Kitchen notes: {notes}")
        result.extend(b"\x1bE\x00")
    line("-" * columns)
    items = list(batch.items.all() if batch else order.items.all())
    subtotal = sum(item.line_total for item in items) if batch else order.subtotal
    delivery_charge = 0 if batch else order.delivery_charge
    for item in items:
        wrapped(item.name)
        amount(f"{item.quantity} x {item.unit_price:.2f}", item.line_total)
    line("-" * columns)
    amount("Subtotal", subtotal)
    amount("Delivery cost", delivery_charge)
    result.extend(b"\x1bE\x01")
    amount("BATCH TOTAL" if batch else "TOTAL", subtotal + delivery_charge)
    result.extend(b"\x1bE\x00")
    wrapped({
        Order.Fulfillment.DINE_IN: "Cash at counter",
        Order.Fulfillment.TAKEAWAY: "Cash on collection",
        Order.Fulfillment.DELIVERY: "Cash on delivery",
    }[order.fulfillment])
    if order.fulfillment == Order.Fulfillment.DELIVERY:
        line("-" * columns)
        line("Deliver to")
        for text in (order.address, order.landmark, f"{order.city} - {order.pincode}"):
            wrapped(text)
        location = delivery_location_url(order)
        if location:
            qr = qrcode.QRCode(border=4, error_correction=qrcode.constants.ERROR_CORRECT_M)
            qr.add_data(location)
            qr.make(fit=True)
            matrix = qr.get_matrix()
            scale = 4
            width = len(matrix) * scale
            result.extend(b"\x1ba\x01\x1b3\x18")
            # ESC * 33 prints 24-dot vertical bands, including the QR's quiet zone.
            for top in range(0, width, 24):
                result.extend(b"\x1b*\x21" + width.to_bytes(2, "little"))
                for x in range(width):
                    for band in range(3):
                        value = 0
                        for bit in range(8):
                            y = top + band * 8 + bit
                            if y < width and matrix[y // scale][x // scale]:
                                value |= 1 << (7 - bit)
                        result.append(value)
                result.extend(b"\n")
            result.extend(b"\x1b2")
            line("Scan for delivery location")
            result.extend(b"\x1ba\x00")
        else:
            wrapped("No pinned location saved. Confirm address with customer.")
    line("-" * columns)
    line("Kitchen copy" if kot else "Thank you! Visit again.")
    result.extend(b"\n\n\n")
    return bytes(result)
