import hashlib
import json
from decimal import Decimal, InvalidOperation

from django import forms
from django.core.validators import RegexValidator

from .menu_catalog import available_variants, menu_context
from .models import Order, OrderItem


class CounterOrderForm(forms.Form):
    request_id = forms.UUIDField(widget=forms.HiddenInput)
    items = forms.JSONField(widget=forms.HiddenInput)
    fulfillment = forms.ChoiceField(choices=(
        (Order.Fulfillment.TAKEAWAY, "Takeaway"),
    ), label="Order type")
    payment_status = forms.ChoiceField(choices=Order.PaymentStatus.choices, label="Payment status")
    payment_method = forms.ChoiceField(choices=(
        (Order.PaymentMethod.CASH, "Cash"), (Order.PaymentMethod.UPI, "UPI"),
    ), label="Payment method")
    token_number = forms.CharField(max_length=20, required=False, label="Token number (optional)")
    customer_name = forms.CharField(max_length=120, required=False, label="Customer name")
    mobile = forms.CharField(
        max_length=10, required=False, label="Phone",
        validators=[RegexValidator(r"^[0-9]{10}$", "Enter a 10-digit phone number, or leave it blank.")],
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
        if self.data.get("order_id") or self.data.get("dining_table"):
            self.add_error(None, "Table billing has been removed. Start a new takeaway order.")
        if hasattr(self, "subtotal") and self.subtotal > Decimal("99999999.99"):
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
    return {"categories": categories}


def counter_fingerprint(post):
    fields = {name: post.get(name, "") for name in CounterOrderForm.base_fields}
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode("utf-8")).hexdigest()
