from django import template

from customer.models import Order

register = template.Library()


@register.simple_tag
def recent_hotel_orders(user):
    if not user.has_perm("customer.view_order"):
        return Order.objects.none()
    return Order.objects.order_by("-created_at", "-pk")[:5]
