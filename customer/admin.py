from base64 import b64encode
from io import BytesIO

import qrcode
from qrcode.image.svg import SvgPathImage

from django.contrib import admin
from django.contrib import messages
from django import forms
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponseNotAllowed, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils.html import format_html
from django.utils import timezone

from .models import (
    CategoryItem, DeliveryBand, DeliverySettings, HotelSettings, MenuCategory,
    MenuItem, MenuVariant, Order, OrderItem,
)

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


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    change_form_template = "admin/customer/order/change_form.html"
    fieldsets = (
        ("Order status", {"fields": ("status",)}),
        ("Customer and order", {"fields": ("order_number", "customer", "customer_name", "mobile", "fulfillment")}),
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
    list_filter = ("fulfillment", "status", "created_at")
    search_fields = (
        "order_number",
        "customer_name",
        "mobile",
        "customer__email",
        "address",
    )
    readonly_fields = (
        "order_number", "customer", "customer_name", "mobile", "fulfillment",
        "address", "city", "pincode", "landmark", "latitude", "longitude",
        "delivery_distance_km", "subtotal", "delivery_charge", "total",
        "payment_method", "created_at", "updated_at", "pinned_location",
    )
    inlines = (OrderItemInline,)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_urls(self):
        return [
            path("pending-alerts/", self.admin_site.admin_view(self.pending_alerts), name="customer_order_pending_alerts"),
            path("<int:order_id>/accept/", self.admin_site.admin_view(self.accept_order), name="customer_order_accept"),
            path("<int:order_id>/print/", self.admin_site.admin_view(self.print_order), name="customer_order_print"),
        ] + super().get_urls()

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

    def print_order(self, request, order_id):
        if request.method != "GET":
            return HttpResponseNotAllowed(["GET"])
        order = get_object_or_404(Order.objects.prefetch_related("items"), pk=order_id)
        if not self.has_view_or_change_permission(request, order):
            raise PermissionDenied
        location_url = None
        location_qr = None
        if order.fulfillment == Order.Fulfillment.DELIVERY and order.latitude is not None and order.longitude is not None:
            location_url = f"https://www.google.com/maps/search/?api=1&query={order.latitude},{order.longitude}"
            image = qrcode.make(location_url, image_factory=SvgPathImage, border=4)
            output = BytesIO()
            image.save(output)
            location_qr = b64encode(output.getvalue()).decode("ascii")
        return render(request, "admin/customer/order/print_order.html", {
            "order": order,
            "location_url": location_url,
            "location_qr": location_qr,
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
