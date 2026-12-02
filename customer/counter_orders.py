import hashlib
import json
from decimal import Decimal, InvalidOperation

from django import forms
from django.core.validators import RegexValidator

from .menu_catalog import available_variants, menu_context
from .models import DiningRoom, DiningTable, Order, OrderItem


class CounterOrderForm(forms.Form):
    request_id = forms.UUIDField(widget=forms.HiddenInput)
    order_id = forms.IntegerField(required=False, min_value=1, widget=forms.HiddenInput)
    items = forms.JSONField(widget=forms.HiddenInput)
    fulfillment = forms.ChoiceField(choices=Order.Fulfillment.choices, label="Order type")
    dining_table = forms.ModelChoiceField(
        queryset=DiningTable.objects.filter(available=True, room__available=True).select_related("room"),
        required=False, label="Table",
    )
    customer_name = forms.CharField(max_length=120, required=False, label="Customer name")
    mobile = forms.CharField(
        max_length=10, required=False, label="Phone",
        validators=[RegexValidator(r"^[0-9]{10}$", "Enter a 10-digit phone number, or leave it blank.")],
    )
    address = forms.CharField(max_length=255, required=False, label="Delivery address")
    city = forms.CharField(max_length=100, required=False, label="City")
    pincode = forms.CharField(
        max_length=6, required=False, label="PIN code",
        validators=[RegexValidator(r"^[0-9]{6}$", "Enter a 6-digit PIN code, or leave it blank.")],
    )
    delivery_charge = forms.DecimalField(
        max_digits=8, decimal_places=2, min_value=0, required=False, label="Delivery charge",
    )
    latitude = forms.DecimalField(
        max_digits=9, decimal_places=6, min_value=-90, max_value=90, required=False, label="Latitude",
    )
    longitude = forms.DecimalField(
        max_digits=9, decimal_places=6, min_value=-180, max_value=180, required=False, label="Longitude",
    )
    kitchen_notes = forms.CharField(
        max_length=500, required=False, label="Kitchen notes", widget=forms.Textarea(attrs={"rows": 2}),
    )

    def clean_items(self):
        items = self.cleaned_data["items"]
        if not isinstance(items, list) or not items or len(items) > 50:
            raise forms.ValidationError("Choose 1 to 50 different menu portions.")
        variants = {variant.pk: variant for variant in available_variants()}
        seen = set()
        self.order_items = []
        self.subtotal = Decimal("0.00")
        for item in items:
            if not isinstance(item, dict):
                raise forms.ValidationError("The item selection is invalid.")
            identifier, quantity = item.get("id"), item.get("quantity")
            if (type(identifier) is not int or type(quantity) is not int or
                    not 1 <= quantity <= 99 or identifier in seen):
                raise forms.ValidationError("Each portion must be selected once, with a quantity from 1 to 99.")
            variant = variants.get(identifier)
            if variant is None:
                raise forms.ValidationError("An item is now out of stock or no longer available. Refresh the menu before ordering.")
            try:
                price = Decimal(str(item.get("price", "")))
            except InvalidOperation:
                raise forms.ValidationError("The selected price is invalid.")
            if not price.is_finite() or price != variant.price:
                raise forms.ValidationError("Menu prices changed. Refresh the menu and review the order.")
            seen.add(identifier)
            self.order_items.append(OrderItem(name=variant.cart_name, quantity=quantity, unit_price=variant.price))
            self.subtotal += variant.price * quantity
        return items

    def clean(self):
        data = super().clean()
        fulfillment = data.get("fulfillment")
        if fulfillment == Order.Fulfillment.DINE_IN and not data.get("dining_table"):
            self.add_error("dining_table", "Choose an active table in a room.")
        if fulfillment != Order.Fulfillment.DINE_IN:
            data["dining_table"] = None
        if fulfillment == Order.Fulfillment.DELIVERY:
            if not data.get("address"):
                self.add_error("address", "Enter the delivery address.")
            if data.get("delivery_charge") is None:
                self.add_error("delivery_charge", "Enter the delivery charge, including 0 for free delivery.")
            if (data.get("latitude") is None) != (data.get("longitude") is None):
                self.add_error("latitude", "Enter both coordinates, or leave both blank.")
        else:
            for field in ("address", "city", "pincode"):
                data[field] = ""
            data["latitude"] = data["longitude"] = None
            data["delivery_charge"] = Decimal("0.00")
        if hasattr(self, "subtotal") and self.subtotal + (data.get("delivery_charge") or 0) > Decimal("99999999.99"):
            self.add_error("items", "The order total exceeds the supported bill amount.")
        return data


def counter_catalog():
    categories = []
    for category in menu_context()["menu_categories"]:
        entries = []
        for entry in category.visible_entries:
            for variant in entry.item.visible_variants:
                entries.append({
                    "id": variant.pk, "name": variant.cart_name, "price": str(variant.price),
                    "available": category.available and entry.item.available and variant.available,
                })
        if entries:
            categories.append({"id": category.pk, "name": category.name, "items": entries})
    open_tables = dict(Order.objects.filter(table_open=True).values_list("dining_table_id", "pk"))
    rooms = [
        {"id": room.pk, "name": room.name, "tables": [
            {"id": table.pk, "name": table.name, "open_order": open_tables.get(table.pk)}
            for table in room.tables.all() if table.available
        ]}
        for room in DiningRoom.objects.filter(available=True).prefetch_related("tables")
    ]
    return {"categories": categories, "rooms": rooms}


def counter_fingerprint(post):
    fields = {name: post.get(name, "") for name in CounterOrderForm.base_fields}
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode("utf-8")).hexdigest()
