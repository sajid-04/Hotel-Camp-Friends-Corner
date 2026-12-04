import textwrap
from decimal import Decimal
from zoneinfo import ZoneInfo

import qrcode
from django.utils import timezone

from .models import HotelSettings, Order


def payment_label(order):
    method = "UPI" if order.payment_method == Order.PaymentMethod.UPI else "Cash"
    if order.payment_status == Order.PaymentStatus.PAID:
        return f"Paid via {method}"
    return f"Unpaid - {method}"


def delivery_location_url(order):
    if order.fulfillment != Order.Fulfillment.DELIVERY or order.latitude is None or order.longitude is None:
        return None
    return f"https://www.google.com/maps/search/?api=1&query={order.latitude},{order.longitude}"


def escpos_receipt(order, paper="80", kot=False, batch=None):
    if paper != "80":
        raise ValueError("Only 80 mm receipts are supported.")
    columns = 48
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
    if not kot:
        line(order.get_payment_status_display().upper())
    line("Hotel Camp Friends Corner")
    if kot:
        line("KITCHEN ORDER TICKET")
    result.extend(b"\x1bE\x00")
    hotel = HotelSettings.objects.get(pk=1)
    wrapped(hotel.address)
    wrapped(f"Phone: {hotel.phone}")
    if hotel.gstin:
        wrapped(f"GSTIN: {hotel.gstin}")
    line("=" * columns)
    result.extend(b"\x1ba\x00")
    wrapped(f"Bill No.: {order.order_number}")
    if batch:
        wrapped(f"Batch #{batch.pk} - NEW ITEMS ONLY")
    line(timezone.localtime(batch.created_at if batch else order.created_at, ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y %H:%M IST"))
    line(order.get_fulfillment_display().upper())
    if order.created_by:
        wrapped(f"Cashier: {order.created_by.get_username()}")
    if order.token_number:
        wrapped(f"Token No.: {order.token_number}")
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
    qty_width, price_width, amount_width = 4, 9, 10
    name_width = columns - qty_width - price_width - amount_width
    def item_row(name, quantity, price, total):
        if len(price) > price_width or len(total) > amount_width:
            wrapped(name)
            wrapped(f"Qty {quantity} x {price}")
            amount("Amount", Decimal(total))
        else:
            parts = textwrap.wrap(name, name_width) or [""]
            line(parts[0].ljust(name_width) + str(quantity).rjust(qty_width) + price.rjust(price_width) + total.rjust(amount_width))
            for part in parts[1:]:
                line(part)
    line("No.Item".ljust(name_width) + "Qty".rjust(qty_width) + "Price".rjust(price_width) + "Amount".rjust(amount_width))
    line("-" * columns)
    for number, item in enumerate(items, 1):
        item_row(f"{number} {item.name}", item.quantity, f"{item.unit_price:.2f}", f"{item.line_total:.2f}")
    line("-" * columns)
    line(f"Total Qty: {sum(item.quantity for item in items)}")
    amount("Subtotal", subtotal)
    if order.fulfillment == Order.Fulfillment.DELIVERY:
        amount("Delivery cost", delivery_charge)
    result.extend(b"\x1bE\x01")
    amount("BATCH TOTAL" if batch else "Grand Total", subtotal + delivery_charge)
    result.extend(b"\x1bE\x00")
    if not kot:
        wrapped(payment_label(order))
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
    result.extend(b"\x1ba\x01")
    line("Kitchen copy" if kot else "Thank You Visit Again..!!")
    result.extend(b"\n\n\n")
    result.extend(b"\x1dVB\x00")
    return bytes(result)
