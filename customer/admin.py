from base64 import b64encode
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

import qrcode
from qrcode.image.svg import SvgPathImage

from django.contrib import admin
from django.contrib import messages
from django.contrib.auth import get_user_model
from django import forms
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponseNotAllowed, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils.html import format_html
from django.utils import timezone

from .models import (
    CategoryItem, DeliveryBand, DeliverySettings, DiningRoom, DiningTable, HotelSettings, MenuCategory,
    MenuItem, MenuVariant, Order, OrderBatch, OrderItem,
)
from .receipts import delivery_location_url, escpos_receipt
from .counter_orders import CounterOrderForm, counter_catalog, counter_fingerprint

admin.site.site_header = "Hotel Camp Friends Corner"
admin.site.site_title = "Friends Corner Admin"
admin.site.index_title = "Hotel administration"


class MenuVariantInline(admin.TabularInline):
    model = MenuVariant
    extra = 0
    min_num = 1
    validate_min = True


class CategoryItemInline(admin.TabularInline):
    model = CategoryItem
    extra = 0
    autocomplete_fields = ("category",)


class StockChoiceAdmin(admin.ModelAdmin):
    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.name == "available":
            return forms.TypedChoiceField(
                choices=((True, "Available"), (False, "Out of stock")),
                coerce=lambda value: value in (True, "True"),
                widget=forms.RadioSelect(attrs={"class": "stock-choices"}),
            )
        return super().formfield_for_dbfield(db_field, request, **kwargs)


@admin.register(MenuItem)
class MenuItemAdmin(StockChoiceAdmin):
    list_display = ("name", "available", "featured")
    list_editable = ("available",)
    list_filter = ("available", "featured")
    search_fields = ("name",)
    inlines = (MenuVariantInline, CategoryItemInline)


@admin.register(MenuCategory)
class MenuCategoryAdmin(StockChoiceAdmin):
    list_display = ("name", "position", "available")
    list_editable = ("position", "available")
    search_fields = ("name", "tags")


class SingletonAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not self.model.objects.exists() and super().has_add_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(HotelSettings)
class HotelSettingsAdmin(SingletonAdmin):
    pass


@admin.register(DeliverySettings)
class DeliverySettingsAdmin(SingletonAdmin):
    pass


@admin.register(DeliveryBand)
class DeliveryBandAdmin(admin.ModelAdmin):
    list_display = ("max_distance_km", "charge")
    list_editable = ("charge",)


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ("name", "quantity", "unit_price")
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


class DiningTableInline(admin.TabularInline):
    model = DiningTable
    extra = 1


@admin.register(DiningRoom)
class DiningRoomAdmin(admin.ModelAdmin):
    list_display = ("name", "position", "available")
    list_editable = ("position", "available")
    inlines = (DiningTableInline,)


@admin.register(DiningTable)
class DiningTableAdmin(admin.ModelAdmin):
    list_display = ("name", "room", "available")
    list_editable = ("available",)
    list_filter = ("room", "available")
    search_fields = ("name", "room__name")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    change_form_template = "admin/customer/order/change_form.html"
    fieldsets = (
        ("Order status", {"fields": ("status",)}),
        ("Customer and order", {"fields": ("order_number", "source", "customer", "customer_name", "mobile", "fulfillment", "table_label", "created_by", "kitchen_notes")}),
        ("Delivery details", {"fields": ("address", "city", "pincode", "landmark", "latitude", "longitude", "delivery_distance_km", "pinned_location")}),
        ("Payment summary", {"fields": ("subtotal", "delivery_charge", "total", "payment_method")}),
        ("Order history", {"fields": ("created_at", "updated_at")}),
    )
    list_display = (
        "order_number",
        "customer_name",
        "mobile",
        "fulfillment",
        "total",
        "status",
        "created_at",
    )
    list_filter = ("source", "fulfillment", "status", "created_at")
    search_fields = (
        "order_number",
        "customer_name",
        "mobile",
        "customer__email",
        "address",
        "table_label",
    )
    readonly_fields = (
        "order_number", "customer", "customer_name", "mobile", "fulfillment",
        "address", "city", "pincode", "landmark", "latitude", "longitude",
        "delivery_distance_km", "subtotal", "delivery_charge", "total",
        "payment_method", "created_at", "updated_at", "pinned_location",
        "source", "table_label", "created_by", "kitchen_notes",
    )
    inlines = (OrderItemInline,)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if obj and obj.batches.exists() and obj.fulfillment == Order.Fulfillment.DINE_IN:
            return (*fields, "status")
        return fields

    def get_urls(self):
        return [
            path("counter/", self.admin_site.admin_view(self.counter_orders), name="customer_order_counter"),
            path("tables/", self.admin_site.admin_view(self.table_orders), name="customer_order_tables"),
            path("<int:order_id>/finish/", self.admin_site.admin_view(self.finish_table), name="customer_order_finish"),
            path("<int:order_id>/batch/<int:batch_id>/kot/", self.admin_site.admin_view(self.print_batch), name="customer_order_batch_kot"),
            path("pending-alerts/", self.admin_site.admin_view(self.pending_alerts), name="customer_order_pending_alerts"),
            path("<int:order_id>/accept/", self.admin_site.admin_view(self.accept_order), name="customer_order_accept"),
            path("<int:order_id>/print/", self.admin_site.admin_view(self.print_order), name="customer_order_print"),
            path("<int:order_id>/kot/", self.admin_site.admin_view(self.print_kot), name="customer_order_kot"),
        ] + super().get_urls()

    def counter_orders(self, request):
        if request.method not in ("GET", "POST"):
            return HttpResponseNotAllowed(["GET", "POST"])
        if not request.user.has_perms(("customer.add_order", "customer.change_order", "customer.view_order")):
            raise PermissionDenied

        def saved_response(batch, created):
            order = batch.order
            if batch.created_by_id != request.user.pk:
                raise PermissionDenied
            if batch.fingerprint != fingerprint:
                return JsonResponse({"error": "This order was already saved with different details. Start a new counter order."}, status=409)
            return JsonResponse({
                "created": created, "number": order.order_number, "total": str(order.total),
                "kot_url": reverse("admin:customer_order_batch_kot", args=[order.pk, batch.pk]),
                "table_open": order.table_open,
                "is_table_order": order.fulfillment == Order.Fulfillment.DINE_IN,
                "tables_url": reverse("admin:customer_order_tables"),
                "print_url": reverse(
                    "admin:customer_order_batch_kot" if order.fulfillment == Order.Fulfillment.DINE_IN else "admin:customer_order_print",
                    args=[order.pk, batch.pk] if order.fulfillment == Order.Fulfillment.DINE_IN else [order.pk],
                ),
                "detail_url": reverse("admin:customer_order_change", args=[order.pk]),
            }, status=201 if created else 200)

        selected_order = None
        if request.method == "GET" and request.GET.get("order"):
            if not request.GET["order"].isdigit():
                return JsonResponse({"error": "Select a valid open table order."}, status=400)
            selected_order = get_object_or_404(
                Order.objects.prefetch_related("items"), pk=request.GET["order"],
                table_open=True, source=Order.Source.COUNTER, fulfillment=Order.Fulfillment.DINE_IN,
            )
        initial = {
            "request_id": uuid4(), "items": [], "fulfillment": Order.Fulfillment.DINE_IN,
        }
        if selected_order:
            initial.update({
                "order_id": selected_order.pk, "dining_table": selected_order.dining_table_id,
                "customer_name": selected_order.customer_name, "mobile": selected_order.mobile,
            })
        form = CounterOrderForm(request.POST if request.method == "POST" else None, initial=initial)
        if request.method == "POST":
            fingerprint = counter_fingerprint(request.POST)
            try:
                token = form.fields["request_id"].clean(request.POST.get("request_id"))
            except forms.ValidationError:
                token = None
            if token:
                existing = OrderBatch.objects.select_related("order").filter(request_id=token).first()
                if existing:
                    return saved_response(existing, False)
                legacy = Order.objects.filter(counter_request_id=token).first()
                if legacy:
                    return JsonResponse({"error": "This request belongs to an older saved order. Reopen it from order history; do not save again."}, status=409)
            if form.is_valid():
                data = form.cleaned_data
                table = data["dining_table"]
                with transaction.atomic():
                    get_user_model().objects.select_for_update().get(pk=request.user.pk)
                    if table:
                        table = get_object_or_404(DiningTable.objects.select_for_update().select_related("room"), pk=table.pk)
                        if not table.available or not table.room.available:
                            return JsonResponse({"error": "This table or room was deactivated. Refresh the table list."}, status=409)
                    existing = OrderBatch.objects.select_related("order").filter(request_id=token).first()
                    if existing:
                        return saved_response(existing, False)
                    if data["order_id"]:
                        order = get_object_or_404(
                            Order.objects.select_for_update(), pk=data["order_id"],
                            source=Order.Source.COUNTER, fulfillment=Order.Fulfillment.DINE_IN,
                        )
                        if not order.table_open or data["fulfillment"] != Order.Fulfillment.DINE_IN or order.dining_table_id != getattr(table, "pk", None):
                            return JsonResponse({"error": "This table order is closed or the table was changed. Open the table list again."}, status=409)
                        if order.total + form.subtotal > Decimal("99999999.99"):
                            return JsonResponse({"error": "The combined bill exceeds the supported total."}, status=400)
                        order.subtotal += form.subtotal
                        order.total += form.subtotal
                        order.save(update_fields=("subtotal", "total", "updated_at"))
                    else:
                        if table and Order.objects.filter(dining_table=table, table_open=True).exists():
                            return JsonResponse({"error": "This table already has an open order. Use Open tables to add dishes to it."}, status=409)
                        order = Order.objects.create(
                            counter_fingerprint=fingerprint, source=Order.Source.COUNTER,
                            counter_request_id=data["request_id"],
                            created_by=request.user, customer=None,
                            customer_name=data["customer_name"], mobile=data["mobile"],
                            fulfillment=data["fulfillment"], dining_table=table,
                            table_open=data["fulfillment"] == Order.Fulfillment.DINE_IN,
                            table_label=str(table) if table else "", kitchen_notes=data["kitchen_notes"],
                            address=data["address"], city=data["city"], pincode=data["pincode"],
                            latitude=data["latitude"], longitude=data["longitude"],
                            subtotal=form.subtotal, delivery_charge=data["delivery_charge"],
                            total=form.subtotal + data["delivery_charge"],
                            payment_method="cash", status=Order.Status.CONFIRMED,
                        )
                    batch = OrderBatch.objects.create(
                        order=order, request_id=data["request_id"], fingerprint=fingerprint,
                        created_by=request.user, kitchen_notes=data["kitchen_notes"],
                    )
                    for item in form.order_items:
                        item.order = order
                        item.batch = batch
                    OrderItem.objects.bulk_create(form.order_items)
                    if data["order_id"]:
                        self.log_change(request, order, f"Added kitchen batch #{batch.pk}.")
                    else:
                        self.log_addition(request, order, "Counter order confirmed; delivery charge entered by staff.")
                    return saved_response(batch, True)
            if request.headers.get("Accept") == "application/json":
                errors = [
                    f"{(form.fields[field].label or field.replace('_', ' ').title()) if field in form.fields else 'Order'}: {' '.join(messages)}"
                    for field, messages in form.errors.items()
                ]
                return JsonResponse({"error": " ".join(errors)}, status=400)
        context = {
            **self.admin_site.each_context(request), "title": "Counter orders",
            "form": form, "catalog": counter_catalog(),
            "table_order": selected_order,
        }
        return render(request, "admin/customer/order/counter.html", context, status=400 if form.errors else 200)

    def table_orders(self, request):
        if request.method != "GET":
            return HttpResponseNotAllowed(["GET"])
        if not request.user.has_perms(("customer.view_order", "customer.change_order", "customer.add_order")):
            raise PermissionDenied
        orders = Order.objects.filter(table_open=True).prefetch_related("items", "batches").order_by("table_label")
        return render(request, "admin/customer/order/tables.html", {
            **self.admin_site.each_context(request), "title": "Open table orders", "table_orders": orders,
        })

    def finish_table(self, request, order_id):
        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])
        if not request.user.has_perms(("customer.change_order", "customer.view_order", "customer.add_order")):
            raise PermissionDenied
        with transaction.atomic():
            order = get_object_or_404(
                Order.objects.select_for_update(), pk=order_id,
                source=Order.Source.COUNTER, fulfillment=Order.Fulfillment.DINE_IN,
            )
            closed = False
            if order.table_open:
                order.table_open = False
                order.status = Order.Status.COMPLETED
                order.save(update_fields=("table_open", "status", "updated_at"))
                self.log_change(request, order, "Finished table and released it for a new order.")
                closed = True
        return JsonResponse({
            "closed": closed, "print_url": reverse("admin:customer_order_print", args=[order.pk]),
            "number": order.order_number,
        })

    def pending_alerts(self, request):
        if request.method != "GET":
            return HttpResponseNotAllowed(["GET"])
        if not request.user.has_perm("customer.view_order") or not self.has_view_permission(request):
            raise PermissionDenied
        pending_ids = list(Order.objects.filter(status=Order.Status.NEW).order_by("pk").values_list("pk", flat=True))
        order = Order.objects.filter(pk__in=pending_ids, status=Order.Status.NEW).prefetch_related("items").order_by("created_at", "pk").first()
        next_order = None
        if order:
            if not self.has_view_or_change_permission(request, order):
                raise PermissionDenied
            next_order = {
                "id": order.pk,
                "number": order.order_number,
                "customer": order.customer_name,
                "fulfillment": order.get_fulfillment_display(),
                "total": str(order.total),
                "items": [{"name": item.name, "quantity": item.quantity} for item in order.items.all()],
                "detail_url": reverse("admin:customer_order_change", args=[order.pk]),
                "print_url": reverse("admin:customer_order_print", args=[order.pk]),
                "accept_url": reverse("admin:customer_order_accept", args=[order.pk]),
                "can_accept": self.has_change_permission(request, order),
            }
        return JsonResponse({"pending_ids": pending_ids, "next_order": next_order})

    def accept_order(self, request, order_id):
        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])
        order = get_object_or_404(Order, pk=order_id)
        if not self.has_change_permission(request, order):
            raise PermissionDenied
        with transaction.atomic():
            updated = Order.objects.filter(pk=order.pk, status=Order.Status.NEW).update(
                status=Order.Status.CONFIRMED, updated_at=timezone.now(),
            )
            if updated:
                order.status = Order.Status.CONFIRMED
                self.log_change(request, order, "Accepted order.")
        if request.headers.get("Accept") == "application/json":
            if not updated:
                return JsonResponse({"accepted": False}, status=409)
            return JsonResponse({
                "accepted": True,
                "order": {
                    "id": order.pk,
                    "number": order.order_number,
                    "print_url": reverse("admin:customer_order_print", args=[order.pk]),
                },
            })
        if updated:
            messages.success(request, f"Order #{order.order_number} accepted.")
        else:
            messages.warning(request, f"Order #{order.order_number} is no longer new and was not changed.")
        return redirect("admin:customer_order_change", order.pk)

    def print_kot(self, request, order_id):
        return self.print_order(request, order_id, kot=True)

    def print_batch(self, request, order_id, batch_id):
        return self.print_order(request, order_id, kot=True, batch_id=batch_id)

    def print_order(self, request, order_id, kot=False, batch_id=None):
        if request.method != "GET":
            return HttpResponseNotAllowed(["GET"])
        order = get_object_or_404(Order.objects.prefetch_related("items"), pk=order_id)
        if not self.has_view_or_change_permission(request, order):
            raise PermissionDenied
        if order.table_open and not kot:
            return JsonResponse({"error": "Use Finish & print bill in Open tables before printing the final bill."}, status=409)
        if kot and batch_id is None and order.batches.exists() and order.fulfillment == Order.Fulfillment.DINE_IN:
            return JsonResponse({"error": "Print an individual batch KOT from Open tables or the saved order details."}, status=409)
        batch = get_object_or_404(OrderBatch, pk=batch_id, order=order) if batch_id else None
        items = batch.items.all() if batch else order.items.all()
        ticket_subtotal = sum((item.line_total for item in items), Decimal("0.00")) if batch else order.subtotal
        ticket_charge = Decimal("0.00") if batch else order.delivery_charge
        if request.GET.get("format") == "escpos":
            paper = request.GET.get("paper", "58")
            if paper not in ("58", "80"):
                return JsonResponse({"error": "Select 58 mm or 80 mm paper."}, status=400)
            try:
                data = escpos_receipt(order, paper, kot=kot, batch=batch)
            except (UnicodeEncodeError, ValueError):
                return JsonResponse({
                    "error": "This receipt contains characters unsupported by direct ESC/POS text printing. Use system printing to preserve the customer details.",
                }, status=422)
            return JsonResponse({"data": b64encode(data).decode("ascii")})
        location_url = delivery_location_url(order)
        location_qr = None
        if location_url:
            image = qrcode.make(location_url, image_factory=SvgPathImage, border=4)
            output = BytesIO()
            image.save(output)
            location_qr = b64encode(output.getvalue()).decode("ascii")
        return render(request, "admin/customer/order/print_order.html", {
            "order": order,
            "location_url": location_url,
            "location_qr": location_qr,
            "is_kot": kot,
            "batch": batch, "receipt_items": items,
            "ticket_subtotal": ticket_subtotal, "ticket_charge": ticket_charge,
            "ticket_total": ticket_subtotal + ticket_charge,
            "ticket_notes": batch.kitchen_notes if batch else order.kitchen_notes,
            "print_target": "kitchen" if batch and order.fulfillment == Order.Fulfillment.DINE_IN else "counter",
        })

    @admin.display(description="Pinned delivery location")
    def pinned_location(self, order):
        if order.latitude is None or order.longitude is None:
            return "Not applicable"
        return format_html(
            '<a href="https://www.google.com/maps/search/?api=1&query={},{}" '
            'target="_blank" rel="noopener">Open in Google Maps</a>',
            order.latitude,
            order.longitude,
        )
