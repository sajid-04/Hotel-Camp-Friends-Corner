import json
from base64 import b64decode
from xml.etree import ElementTree
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission, User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import CategoryItem, DeliveryBand, DeliverySettings, DiningRoom, DiningTable, HotelSettings, MenuCategory, MenuItem, MenuVariant, Order, OrderItem
from .menu_catalog import get_menu_catalog
from .views import get_driving_distance_km


class CheckoutOrderTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='customer@example.com',
            email='customer@example.com',
            password='test-password',
        )
        self.client.force_login(self.customer)

    def order_payload(self, **overrides):
        payload = {
            'full_name': 'Test Customer',
            'mobile': '9876543210',
            'address': 'House 10',
            'city': 'Belagavi',
            'pincode': '590001',
            'latitude': '15.860000',
            'longitude': '74.500000',
            'payment_method': 'cod',
            'quoted_delivery_charge': '30',
            'cart_data': json.dumps([
                {'name': 'Chicken Dum Biryani', 'price': 190, 'quantity': 2},
                {'name': 'Plain Rice', 'price': 90, 'quantity': 1},
            ]),
        }
        payload.update(overrides)
        return payload

    def test_menu_catalog_parses_portions_and_unavailable_prices(self):
        catalog = get_menu_catalog()

        self.assertEqual(
            catalog['Chl. Masala - Qtr. (4 Piece)'],
            Decimal('240'),
        )
        self.assertEqual(
            catalog['Chl. Masala - Half (8 Piece)'],
            Decimal('400'),
        )
        self.assertIn('Chl. Dry Fry (7 Piece) - Qtr. (4 Piece)', catalog)
        self.assertNotIn('Chl. Dry Fry (7 Piece) - Half (8 Piece)', catalog)

    @patch('customer.views.get_driving_distance_km', return_value=3.25)
    def test_place_order_saves_items_and_server_calculated_delivery(self, get_distance):
        cart_data = json.loads(self.order_payload()['cart_data'])
        cart_data[0]['price'] = 1
        cart_data[1]['price'] = 999999
        response = self.client.post(
            reverse('checkout'),
            self.order_payload(
                cart_data=json.dumps(cart_data),
                delivery_charge='0',
                total='1',
            ),
        )

        self.assertRedirects(response, reverse('cart'))
        self.assertFalse(Order.objects.exists())
        get_distance.assert_not_called()
        response = self.client.post(
            reverse('checkout'), self.order_payload(delivery_charge='0', total='1'),
        )
        order = Order.objects.get()
        self.assertRedirects(
            response,
            reverse('order_confirmation', args=[order.pk]),
        )
        self.assertEqual(order.customer, self.customer)
        self.assertEqual(order.fulfillment, Order.Fulfillment.DELIVERY)
        self.assertEqual(order.delivery_distance_km, Decimal('3.25'))
        self.assertEqual(order.subtotal, Decimal('470.00'))
        self.assertEqual(order.delivery_charge, Decimal('30.00'))
        self.assertEqual(order.total, Decimal('500.00'))
        self.assertEqual(OrderItem.objects.filter(order=order).count(), 2)
        get_distance.assert_called_once_with(15.86, 74.5)
        self.assertContains(
            self.client.get(reverse('order_confirmation', args=[order.pk])),
            'Delivery (3.25 km)',
        )
        self.assertContains(
            self.client.get(reverse('my_orders')),
            order.order_number,
        )

    @patch('customer.views.get_driving_distance_km')
    def test_takeaway_order_needs_no_location_or_delivery_charge(self, get_distance):
        response = self.client.post(
            reverse('checkout'),
            self.order_payload(
                fulfillment='takeaway',
                address='', city='', pincode='', latitude='', longitude='',
                delivery_charge='500',
            ),
        )

        order = Order.objects.get()
        self.assertRedirects(response, reverse('order_confirmation', args=[order.pk]))
        self.assertEqual(order.fulfillment, Order.Fulfillment.TAKEAWAY)
        self.assertEqual(order.address, '')
        self.assertIsNone(order.latitude)
        self.assertIsNone(order.longitude)
        self.assertIsNone(order.delivery_distance_km)
        self.assertEqual(order.delivery_charge, Decimal('0.00'))
        self.assertEqual(order.total, Decimal('470.00'))
        get_distance.assert_not_called()
        confirmation = self.client.get(reverse('order_confirmation', args=[order.pk]))
        self.assertContains(confirmation, 'Collect from Hotel Camp Friends Corner')
        self.assertContains(confirmation, 'Cash on Collection')
        self.assertNotContains(confirmation, 'Delivery (')
        self.assertContains(self.client.get(reverse('my_orders')), 'Takeaway')

    def test_delivery_line_only_appears_in_delivery_checkout(self):
        takeaway = self.client.get(reverse('checkout'), {'fulfillment': 'takeaway'})
        delivery = self.client.get(reverse('checkout'), {'fulfillment': 'delivery'})

        self.assertNotContains(takeaway, 'id="checkoutDelivery"')
        self.assertContains(delivery, 'id="checkoutDelivery"')

    def test_public_checkout_rejects_counter_dine_in(self):
        response = self.client.post(reverse('checkout'), self.order_payload(fulfillment='dine_in'))
        self.assertRedirects(response, reverse('cart'))
        self.assertFalse(Order.objects.exists())

    @patch('customer.views.get_driving_distance_km', return_value=3.25)
    def test_delivery_quote_and_order_do_not_require_house_number(self, get_distance):
        response = self.client.post(reverse('calculate_delivery'), {
            'latitude': '15.860000', 'longitude': '74.500000',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            'success': True, 'distance': 3.2, 'delivery_charge': 30,
        })

        response = self.client.post(
            reverse('checkout'), self.order_payload(address='')
        )
        order = Order.objects.get()
        self.assertRedirects(response, reverse('order_confirmation', args=[order.pk]))
        self.assertEqual(order.address, '')
        self.assertEqual(order.delivery_charge, Decimal('30.00'))
        self.assertEqual(order.total, Decimal('500.00'))
        self.assertEqual(get_distance.call_count, 2)

    @patch('customer.views.get_driving_distance_km')
    def test_delivery_rejects_invalid_coordinates_or_oversized_house_number(self, get_distance):
        response = self.client.post(reverse('calculate_delivery'), {
            'latitude': 'nan', 'longitude': '74.5',
        })
        self.assertEqual(response.status_code, 400)
        response = self.client.post(
            reverse('checkout'), self.order_payload(address='x' * 256)
        )
        self.assertRedirects(response, reverse('checkout') + '?fulfillment=delivery')
        self.assertFalse(Order.objects.exists())
        get_distance.assert_not_called()

    def test_takeaway_validation_error_keeps_selected_type(self):
        response = self.client.post(
            reverse('checkout'), self.order_payload(fulfillment='takeaway', mobile='')
        )
        self.assertRedirects(response, reverse('checkout') + '?fulfillment=takeaway')
        self.assertFalse(Order.objects.exists())

    @patch('customer.views.get_driving_distance_km')
    def test_delivery_still_requires_a_location(self, get_distance):
        response = self.client.post(
            reverse('checkout'),
            self.order_payload(fulfillment='delivery', address='', latitude='', longitude=''),
        )
        self.assertRedirects(response, reverse('checkout') + '?fulfillment=delivery')
        self.assertFalse(Order.objects.exists())
        get_distance.assert_not_called()

    def test_invalid_fulfillment_is_rejected(self):
        response = self.client.post(
            reverse('checkout'), self.order_payload(fulfillment='unknown')
        )
        self.assertRedirects(response, reverse('cart'))
        self.assertFalse(Order.objects.exists())

    def test_takeaway_checkout_preserved_through_signin(self):
        self.client.logout()
        checkout_url = reverse('checkout') + '?fulfillment=takeaway'
        response = self.client.get(checkout_url)
        signin_url = response.url
        self.assertTrue(signin_url.startswith(reverse('signin') + '?next='))
        self.assertContains(self.client.get(signin_url), 'name="next" value="/checkout/?fulfillment=takeaway"')
        response = self.client.post(signin_url, {
            'email': 'customer@example.com',
            'password': 'test-password',
            'next': checkout_url,
        })
        self.assertRedirects(response, checkout_url)
        page = self.client.get(checkout_url)
        self.assertContains(page, 'name="fulfillment" value="takeaway"')
        self.assertContains(page, 'disabled hidden')
        self.assertContains(page, 'Cash on Collection')

    def test_signin_rejects_external_next_url(self):
        self.client.logout()
        response = self.client.post(reverse('signin'), {
            'email': 'customer@example.com',
            'password': 'test-password',
            'next': 'https://example.com/',
        })
        self.assertRedirects(response, reverse('account'))

    @patch('customer.views.get_driving_distance_km')
    def test_invalid_cart_does_not_create_order(self, get_distance):
        response = self.client.post(
            reverse('checkout'),
            self.order_payload(cart_data='[]'),
        )

        self.assertRedirects(response, reverse('cart'))
        self.assertFalse(Order.objects.exists())
        get_distance.assert_not_called()

    @patch('customer.views.get_driving_distance_km')
    def test_unknown_menu_item_does_not_create_order(self, get_distance):
        response = self.client.post(
            reverse('checkout'),
            self.order_payload(
                cart_data=json.dumps([
                    {'name': 'Customer-chosen item', 'price': 1, 'quantity': 1},
                ]),
            ),
        )

        self.assertRedirects(response, reverse('cart'))
        self.assertFalse(Order.objects.exists())
        get_distance.assert_not_called()

    def test_customer_cannot_view_another_customers_order(self):
        other_customer = User.objects.create_user(
            username='other@example.com',
            email='other@example.com',
            password='test-password',
        )
        order = Order.objects.create(
            customer=other_customer,
            customer_name='Other Customer',
            mobile='9876543210',
            address='House 10',
            city='Belagavi',
            pincode='590001',
            latitude=Decimal('15.860000'),
            longitude=Decimal('74.500000'),
            delivery_distance_km=Decimal('1.00'),
            subtotal=Decimal('100.00'),
            delivery_charge=Decimal('20.00'),
            total=Decimal('120.00'),
        )

        response = self.client.get(
            reverse('order_confirmation', args=[order.pk])
        )

        self.assertEqual(response.status_code, 404)

    @override_settings(GOOGLE_MAPS_BROWSER_API_KEY='maps-browser-key')
    def test_checkout_renders_configured_google_maps_key(self):
        response = self.client.get(reverse('checkout'))

        self.assertEqual(
            response.context['google_maps_browser_api_key'],
            'maps-browser-key',
        )
        self.assertContains(response, r'maps\u002Dbrowser\u002Dkey')
        self.assertContains(response, 'Choose Location on Map')
        self.assertContains(response, 'gestureHandling: "greedy"')

    @override_settings(GOOGLE_MAPS_SERVER_API_KEY='server-key')
    @patch('customer.views.requests.post')
    def test_google_route_uses_driving_distance_in_metres(self, post):
        post.return_value.json.return_value = {'routes': [{'distanceMeters': 3250}]}

        self.assertEqual(get_driving_distance_km(15.86, 74.5), 3.25)
        args, kwargs = post.call_args
        self.assertEqual(args[0], 'https://routes.googleapis.com/directions/v2:computeRoutes')
        self.assertEqual(kwargs['headers']['X-Goog-FieldMask'], 'routes.distanceMeters')
        self.assertEqual(kwargs['headers']['X-Goog-Api-Key'], 'server-key')
        self.assertEqual(kwargs['json']['travelMode'], 'DRIVE')
        self.assertEqual(
            kwargs['json']['destination']['location']['latLng'],
            {'latitude': 15.86, 'longitude': 74.5},
        )

    @override_settings(GOOGLE_MAPS_SERVER_API_KEY='server-key')
    @patch('customer.views.requests.post')
    def test_google_route_rejects_missing_or_invalid_distance(self, post):
        for data in ({'routes': []}, {'routes': [{'distanceMeters': -1}]},
                     {'routes': [{}]}):
            with self.subTest(data=data):
                post.return_value.json.return_value = data
                with self.assertRaises(ValueError):
                    get_driving_distance_km(15.86, 74.5)


class HotelManagementTests(TestCase):
    setUp = CheckoutOrderTests.setUp
    order_payload = CheckoutOrderTests.order_payload

    def test_menu_changes_apply_to_display_featured_and_checkout(self):
        item = MenuItem.objects.get(name='Chicken Dum Biryani')
        variant = item.variants.get()
        variant.price = Decimal('215.00')
        variant.save()

        page = self.client.get(reverse('menu'))
        self.assertContains(page, 'Chicken Dum Biryani')
        self.assertContains(page, '₹215.00')
        self.assertEqual(get_menu_catalog()['Chicken Dum Biryani'], Decimal('215.00'))

        response = self.client.post(reverse('checkout'), self.order_payload(
            fulfillment='takeaway',
            cart_data=json.dumps([{'name': item.name, 'price': 190, 'quantity': 1}]),
        ))
        self.assertRedirects(response, reverse('cart'))
        self.assertFalse(Order.objects.exists())
        response = self.client.post(reverse('checkout'), self.order_payload(
            fulfillment='takeaway',
            cart_data=json.dumps([{'name': item.name, 'price': 215, 'quantity': 1}]),
        ))
        order = Order.objects.get()
        self.assertRedirects(response, reverse('order_confirmation', args=[order.pk]))
        self.assertEqual(order.subtotal, Decimal('215.00'))

        item.available = False
        item.save()
        page = self.client.get(reverse('menu'))
        self.assertContains(page, 'Chicken Dum Biryani')
        self.assertContains(page, 'Out of stock')
        card = next(card for card in page.context['featured_cards'] if card['item'].pk == item.pk)
        self.assertFalse(card['available'])
        self.assertNotIn(item.name, get_menu_catalog())
        self.client.post(reverse('checkout'), self.order_payload(
            fulfillment='takeaway',
            cart_data=json.dumps([{'name': item.name, 'price': 215, 'quantity': 1}]),
        ))
        self.assertEqual(Order.objects.count(), 1)

    def test_disabling_category_removes_its_items_from_checkout(self):
        category = MenuCategory.objects.get(name='DESSERTS')
        category.available = False
        category.save()
        page = self.client.get(reverse('menu'))
        self.assertContains(page, 'Caramel Pudding')
        self.assertContains(page, 'DESSERTS')
        self.assertContains(page, 'Out of stock')
        self.assertNotIn('Caramel Pudding', get_menu_catalog())

    def test_staff_can_set_stock_on_item_and_category_lists(self):
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        self.client.force_login(staff)
        item = MenuItem.objects.get(name='Chicken Dum Biryani')
        category = MenuCategory.objects.get(name='DESSERTS')
        for obj, changelist in (
            (item, 'admin:customer_menuitem_changelist'),
            (category, 'admin:customer_menucategory_changelist'),
        ):
            with self.subTest(model=changelist):
                url = reverse(changelist) + '?q=' + obj.name.replace(' ', '+')
                page = self.client.get(url)
                self.assertContains(page, 'Out of stock')
                for available in (False, True):
                    data = {
                        'form-TOTAL_FORMS': '1', 'form-INITIAL_FORMS': '1',
                        'form-MIN_NUM_FORMS': '0', 'form-MAX_NUM_FORMS': '1000',
                        'form-0-id': str(obj.pk), 'form-0-available': str(available),
                        '_save': 'Save',
                    }
                    if isinstance(obj, MenuCategory):
                        data['form-0-position'] = str(obj.position)
                    response = self.client.post(url, data)
                    self.assertEqual(response.status_code, 302)
                    obj.refresh_from_db()
                    self.assertEqual(obj.available, available)

    def test_stock_respects_each_section_and_variant(self):
        sold_out = MenuCategory.objects.create(name='Unavailable section', available=False)
        stocked = MenuCategory.objects.create(name='Available section')
        item = MenuItem.objects.create(name='Shared Dish', featured=True)
        CategoryItem.objects.create(category=sold_out, item=item)
        CategoryItem.objects.create(category=stocked, item=item)
        variant = MenuVariant.objects.create(item=item, price=Decimal('90.00'))

        page = self.client.get(reverse('menu'))
        self.assertContains(page, 'Shared Dish')
        self.assertContains(page, 'Unavailable section')
        self.assertEqual(get_menu_catalog()['Shared Dish'], Decimal('90.00'))
        card = next(card for card in page.context['featured_cards'] if card['item'].pk == item.pk)
        self.assertTrue(card['available'])

        variant.available = False
        variant.save()
        page = self.client.get(reverse('menu'))
        self.assertContains(page, 'Shared Dish')
        card = next(card for card in page.context['featured_cards'] if card['item'].pk == item.pk)
        self.assertFalse(card['available'])
        self.assertNotIn('Shared Dish', get_menu_catalog())

    @patch('customer.views.get_driving_distance_km', return_value=3.25)
    def test_admin_delivery_rate_is_used_for_quote_and_order(self, route):
        band = DeliveryBand.objects.get(max_distance_km=4)
        band.charge = Decimal('47.50')
        band.save()
        quote = self.client.post(reverse('calculate_delivery'), {
            'latitude': '15.86', 'longitude': '74.5',
        })
        self.assertEqual(quote.json()['delivery_charge'], 47.5)
        self.client.post(reverse('checkout'), self.order_payload(quoted_delivery_charge='47.50'))
        self.assertEqual(Order.objects.get().delivery_charge, Decimal('47.50'))

    @patch('customer.views.get_driving_distance_km', return_value=3.25)
    def test_changed_delivery_charge_requires_review(self, route):
        band = DeliveryBand.objects.get(max_distance_km=4)
        band.charge = Decimal('47.50')
        band.save()
        response = self.client.post(reverse('checkout'), self.order_payload())
        self.assertRedirects(response, reverse('checkout') + '?fulfillment=delivery')
        self.assertFalse(Order.objects.exists())

    @patch('customer.views.get_driving_distance_km', return_value=3.25)
    def test_delivery_beyond_maximum_is_rejected(self, route):
        settings = DeliverySettings.objects.get(pk=1)
        settings.maximum_distance_km = Decimal('3.00')
        settings.save()
        quote = self.client.post(reverse('calculate_delivery'), {
            'latitude': '15.86', 'longitude': '74.5',
        })
        self.assertEqual(quote.status_code, 400)
        self.assertIn('outside our delivery area', quote.json()['message'])
        self.client.post(reverse('checkout'), self.order_payload())
        self.assertFalse(Order.objects.exists())

    def test_hotel_details_are_displayed(self):
        hotel = HotelSettings.objects.get(pk=1)
        hotel.address = 'Updated restaurant address'
        hotel.opening_hours = '10 AM to 9 PM'
        hotel.save()
        for page in ('home', 'menu'):
            response = self.client.get(reverse(page))
            self.assertContains(response, hotel.address)
            self.assertContains(response, hotel.opening_hours)

    def test_dashboard_requires_staff_and_order_permission(self):
        self.assertEqual(self.client.get(reverse('hotel_dashboard')).status_code, 302)
        self.customer.is_staff = True
        self.customer.save()
        self.assertEqual(self.client.get(reverse('hotel_dashboard')).status_code, 403)

    def test_admin_home_shows_live_orders_to_authorized_staff(self):
        order = Order.objects.create(
            customer=self.customer, customer_name='Recent Customer', mobile='9876543210',
            fulfillment=Order.Fulfillment.TAKEAWAY, subtotal=100, delivery_charge=0, total=100,
        )
        staff = User.objects.create_user('order-staff', password='test-password', is_staff=True)
        staff.user_permissions.add(Permission.objects.get(codename='view_order', content_type__app_label='customer'))
        self.client.force_login(staff)
        response = self.client.get(reverse('admin:index'))
        self.assertContains(response, 'Hotel Camp Friends Corner')
        self.assertContains(response, 'customer/admin.css')
        self.assertContains(response, 'Recent Customer')
        self.assertContains(response, reverse('admin:customer_order_change', args=[order.pk]))
        self.assertContains(response, reverse('hotel_dashboard'))
        order.status = Order.Status.CONFIRMED
        order.save()
        self.assertContains(self.client.get(reverse('admin:index')), 'Confirmed')

    def test_admin_home_limits_recent_orders(self):
        created_at = timezone.now()
        for number in range(6):
            order = Order.objects.create(
                customer=self.customer, customer_name=f'Customer {number}', mobile='9876543210',
                fulfillment=Order.Fulfillment.TAKEAWAY, subtotal=100, delivery_charge=0, total=100,
            )
            Order.objects.filter(pk=order.pk).update(created_at=created_at + timedelta(seconds=number))
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        self.client.force_login(staff)
        response = self.client.get(reverse('admin:index'))
        self.assertNotContains(response, 'Customer 0')
        self.assertContains(response, 'Customer 5')

    def test_admin_management_sections_are_inside_closed_menu(self):
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        self.client.force_login(staff)
        for page in ('admin:index', 'admin:customer_order_changelist'):
            with self.subTest(page=page):
                response = self.client.get(reverse(page))
                html = response.content.decode()
                before_menu, menu = html.split('<details class="hotel-admin-menu">', 1)
                menu, after_menu = menu.split('</details>', 1)
                self.assertIn('Manage your hotel', menu)
                self.assertIn(reverse('admin:customer_menuitem_changelist'), menu)
                self.assertIn(reverse('admin:auth_user_changelist'), menu)
                self.assertIn(reverse('admin:password_change'), menu)
                self.assertIn(reverse('admin:logout'), menu)
                self.assertIn('Recent actions', menu)
                self.assertNotIn(reverse('admin:customer_menuitem_changelist'), before_menu + after_menu)
                self.assertNotIn('id="nav-sidebar"', html)
                if page == 'admin:index':
                    self.assertIn('Recent orders', after_menu)

    def test_admin_login_does_not_show_management_menu(self):
        self.client.logout()
        response = self.client.get(reverse('admin:login'))
        self.assertNotContains(response, 'hotel-menu-toggle')
        self.assertContains(response, 'Log in')

    def test_admin_menu_logout_ends_staff_session(self):
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        self.client.force_login(staff)
        response = self.client.post(reverse('admin:logout'))
        self.assertEqual(response.status_code, 200)
        self.assertRedirects(
            self.client.get(reverse('admin:index')),
            reverse('admin:login') + '?next=' + reverse('admin:index'),
        )

    def test_admin_home_hides_orders_without_order_permission(self):
        Order.objects.create(
            customer=self.customer, customer_name='Private Customer', mobile='9876543210',
            fulfillment=Order.Fulfillment.TAKEAWAY, subtotal=100, delivery_charge=0, total=100,
        )
        staff = User.objects.create_user('other-staff', password='test-password', is_staff=True)
        self.client.force_login(staff)
        response = self.client.get(reverse('admin:index'))
        self.assertNotContains(response, 'Recent orders')
        self.assertNotContains(response, 'Private Customer')
        self.assertNotContains(response, reverse('hotel_dashboard'))

    def test_management_menu_respects_staff_permissions(self):
        staff = User.objects.create_user('menu-staff', password='test-password', is_staff=True)
        staff.user_permissions.add(Permission.objects.get(codename='view_menuitem', content_type__app_label='customer'))
        self.client.force_login(staff)
        response = self.client.get(reverse('admin:index'))
        self.assertContains(response, reverse('admin:customer_menuitem_changelist'))
        self.assertNotContains(response, reverse('admin:customer_order_changelist'))
        self.assertNotContains(response, reverse('admin:auth_user_changelist'))

    def test_dashboard_excludes_cancelled_order_value(self):
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        for status, total in [(Order.Status.NEW, 100), (Order.Status.COMPLETED, 200),
                              (Order.Status.CANCELLED, 500)]:
            Order.objects.create(
                customer=self.customer, customer_name='Test Customer', mobile='9876543210',
                fulfillment=Order.Fulfillment.TAKEAWAY, subtotal=total, delivery_charge=0,
                total=total, status=status,
            )
        self.client.force_login(staff)
        response = self.client.get(reverse('hotel_dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['sales']['count'], 2)
        self.assertEqual(response.context['sales']['total'], Decimal('300.00'))
        self.assertEqual(response.context['active_count'], 1)
        filtered = self.client.get(reverse('hotel_dashboard'), {'start': '2000-01-01', 'end': '2000-12-31'})
        self.assertEqual(filtered.context['sales']['count'], 0)
        self.assertEqual(
            self.client.get(reverse('hotel_dashboard'), {'start': '2026-02-01', 'end': '2026-01-01'}).status_code,
            400,
        )

    def test_order_status_can_be_updated_in_admin(self):
        order = Order.objects.create(
            customer=self.customer, customer_name='Test Customer', mobile='9876543210',
            fulfillment=Order.Fulfillment.TAKEAWAY, subtotal=100, delivery_charge=0, total=100,
        )
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        self.client.force_login(staff)
        response = self.client.post(reverse('admin:customer_order_change', args=[order.pk]), {
            'status': Order.Status.CONFIRMED,
            'payment_status': 'unpaid', 'payment_method': 'cod',
            'items-TOTAL_FORMS': '0', 'items-INITIAL_FORMS': '0',
            'items-MIN_NUM_FORMS': '0', 'items-MAX_NUM_FORMS': '1000',
            '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CONFIRMED)
        self.assertEqual(self.client.get(reverse('admin:customer_order_delete', args=[order.pk])).status_code, 403)

    def test_new_checkout_appears_in_alerts_and_can_be_accepted(self):
        response = self.client.post(reverse('checkout'), self.order_payload(fulfillment='takeaway'))
        order = Order.objects.get()
        self.assertRedirects(response, reverse('order_confirmation', args=[order.pk]))
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        self.client.force_login(staff)
        alert_url = reverse('admin:customer_order_pending_alerts')
        alert = self.client.get(alert_url).json()
        self.assertEqual(alert['pending_ids'], [order.pk])
        self.assertEqual(alert['sound_ids'], [order.pk])
        self.assertEqual(alert['next_order']['number'], order.order_number)
        self.assertTrue(alert['next_order']['can_accept'])
        self.assertTrue(alert['next_order']['items'])
        page = self.client.get(reverse('admin:index'))
        self.assertContains(page, 'hotel-order-dialog')
        self.assertNotContains(page, 'data-order-sound-toggle')
        self.assertNotContains(page, 'id="order-dialog-print"')
        self.assertContains(page, reverse('admin:customer_order_accept', args=[order.pk]))
        self.assertNotContains(page, f'href="{reverse("admin:customer_order_print", args=[order.pk])}')
        self.assertContains(self.client.get(reverse('hotel_dashboard')), 'hotel-order-dialog')
        response = self.client.post(reverse('admin:customer_order_accept', args=[order.pk]))
        self.assertRedirects(response, reverse('admin:customer_order_change', args=[order.pk]))
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CONFIRMED)
        self.assertEqual(self.client.get(alert_url).json(), {'pending_ids': [], 'sound_ids': [], 'next_order': None})
        self.assertTrue(LogEntry.objects.filter(user=staff, object_id=str(order.pk)).exists())
        self.client.force_login(self.customer)
        self.assertContains(self.client.get(reverse('my_orders')), 'Confirmed')

    def test_print_submission_stops_other_device_alarms_without_accepting_or_marking_paid(self):
        from django.test import Client

        order = Order.objects.create(
            customer=self.customer, fulfillment=Order.Fulfillment.TAKEAWAY,
            subtotal=100, delivery_charge=0, total=100,
        )
        other_order = Order.objects.create(
            customer=self.customer, fulfillment=Order.Fulfillment.TAKEAWAY,
            subtotal=50, delivery_charge=0, total=50,
        )
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        self.client.force_login(staff)
        mobile = Client()
        mobile.force_login(staff)
        alerts = reverse('admin:customer_order_pending_alerts')
        submitted = reverse('admin:customer_order_print_submitted', args=[order.pk])
        self.assertEqual(self.client.get(submitted).status_code, 405)
        self.client.get(reverse('admin:customer_order_print', args=[order.pk]), {'format': 'escpos', 'paper': '80'})
        self.assertEqual(mobile.get(alerts).json()['sound_ids'], [order.pk, other_order.pk])
        response = self.client.post(submitted)
        self.assertEqual(response.json(), {'submitted': True, 'order_id': order.pk})
        order.refresh_from_db()
        first_submission = order.print_submitted_at
        self.assertIsNotNone(first_submission)
        self.assertEqual(order.status, Order.Status.NEW)
        self.assertEqual(order.payment_status, Order.PaymentStatus.UNPAID)
        alert = mobile.get(alerts).json()
        self.assertEqual(alert['pending_ids'], [order.pk, other_order.pk])
        self.assertEqual(alert['sound_ids'], [other_order.pk])
        self.assertEqual(alert['next_order']['id'], order.pk)
        self.assertEqual(self.client.post(submitted).status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.print_submitted_at, first_submission)
        self.assertEqual(LogEntry.objects.filter(user=staff, object_id=str(order.pk)).count(), 1)

    def test_accept_only_changes_new_orders(self):
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        self.client.force_login(staff)
        for status in (Order.Status.CONFIRMED, Order.Status.CANCELLED, Order.Status.COMPLETED):
            with self.subTest(status=status):
                order = Order.objects.create(
                    customer=self.customer, customer_name='Test Customer', mobile='9876543210',
                    fulfillment=Order.Fulfillment.TAKEAWAY, subtotal=100, delivery_charge=0,
                    total=100, status=status,
                )
                url = reverse('admin:customer_order_accept', args=[order.pk])
                self.assertEqual(self.client.get(url).status_code, 405)
                response = self.client.post(url, follow=True)
                self.assertContains(response, 'is no longer new and was not changed')
                order.refresh_from_db()
                self.assertEqual(order.status, status)
                self.assertFalse(LogEntry.objects.filter(object_id=str(order.pk)).exists())

    def test_popup_accept_returns_conflict_if_already_handled(self):
        order = Order.objects.create(
            customer=self.customer, customer_name='Test Customer', mobile='9876543210',
            fulfillment=Order.Fulfillment.TAKEAWAY, subtotal=100, delivery_charge=0, total=100,
        )
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        self.client.force_login(staff)
        url = reverse('admin:customer_order_accept', args=[order.pk])
        response = self.client.post(url, HTTP_ACCEPT='application/json')
        self.assertEqual(response.json(), {
            'accepted': True,
            'order': {
                'id': order.pk,
                'number': order.order_number,
                'print_url': reverse('admin:customer_order_print', args=[order.pk]),
            },
        })
        response = self.client.post(url, HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {'accepted': False})
        self.assertEqual(LogEntry.objects.filter(user=staff, object_id=str(order.pk)).count(), 1)

    def test_order_detail_has_grouped_information_and_print_action(self):
        order = Order.objects.create(
            customer=self.customer, customer_name='Test Customer', mobile='9876543210',
            fulfillment=Order.Fulfillment.TAKEAWAY, subtotal=100, delivery_charge=0, total=100,
        )
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        self.client.force_login(staff)
        page = self.client.get(reverse('admin:customer_order_change', args=[order.pk]))
        for text in ('Customer and order', 'Delivery details', 'Payment summary', 'Order history', 'Accept order'):
            self.assertContains(page, text)
        self.assertNotContains(page, f'href="{reverse("admin:customer_order_print", args=[order.pk])}?autoprint=1"')
        self.assertNotContains(page, 'id="order-dialog-print"')
        self.client.post(reverse('admin:customer_order_accept', args=[order.pk]))
        page = self.client.get(reverse('admin:customer_order_change', args=[order.pk]))
        self.assertContains(page, f'href="{reverse("admin:customer_order_print", args=[order.pk])}?autoprint=1"')

    def test_order_alert_accept_and_print_permissions(self):
        order = Order.objects.create(
            customer=self.customer, customer_name='Private Customer', mobile='9876543210',
            fulfillment=Order.Fulfillment.DELIVERY, address='House 10', city='Belagavi',
            pincode='590001', landmark='Near park', delivery_distance_km=Decimal('2.50'),
            subtotal=100, delivery_charge=20, total=120,
        )
        OrderItem.objects.create(order=order, name='Test Dish', quantity=2, unit_price=50)
        viewer = User.objects.create_user('viewer', password='test-password', is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename='view_order', content_type__app_label='customer'))
        alerts = reverse('admin:customer_order_pending_alerts')
        accept = reverse('admin:customer_order_accept', args=[order.pk])
        receipt = reverse('admin:customer_order_print', args=[order.pk])
        submitted = reverse('admin:customer_order_print_submitted', args=[order.pk])
        self.client.force_login(viewer)
        alert = self.client.get(alerts).json()
        self.assertEqual(alert['pending_ids'], [order.pk])
        self.assertFalse(alert['next_order']['can_accept'])
        self.assertContains(self.client.get(reverse('admin:customer_order_changelist'), {'status__exact': 'new'}), order.order_number)
        self.assertEqual(self.client.post(accept).status_code, 403)
        page = self.client.get(receipt)
        for text in ('Private Customer', 'House 10', 'Near park', 'Test Dish', '₹120.00'):
            self.assertContains(page, text)
        self.assertEqual(self.client.post(submitted).status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)

        other = User.objects.create_user('other', password='test-password', is_staff=True)
        self.client.force_login(other)
        self.assertEqual(self.client.get(alerts).status_code, 403)
        self.assertEqual(self.client.post(accept).status_code, 403)
        self.assertEqual(self.client.get(receipt).status_code, 403)
        self.assertEqual(self.client.post(submitted).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(receipt).status_code, 302)
        self.assertEqual(self.client.post(submitted).status_code, 302)

    def test_printer_setup_is_separate_from_menu_and_dashboard_and_requires_order_view(self):
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        self.client.force_login(staff)
        setup_url = reverse('admin:customer_order_printer_setup')
        for url in (reverse('admin:index'), reverse('hotel_dashboard')):
            self.assertNotContains(self.client.get(url), 'class="hotel-printer-settings"')
        self.assertContains(self.client.get(setup_url), 'class="hotel-printer-settings"')
        self.assertEqual(self.client.post(setup_url).status_code, 405)
        viewer = User.objects.create_user('viewer', password='test-password', is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename='view_order', content_type__app_label='customer'))
        self.client.force_login(viewer)
        self.assertEqual(self.client.get(setup_url).status_code, 200)
        other = User.objects.create_user('other', password='test-password', is_staff=True)
        self.client.force_login(other)
        self.assertEqual(self.client.get(setup_url).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(setup_url).status_code, 302)

    def test_accept_requires_csrf_token(self):
        from django.test import Client

        order = Order.objects.create(
            customer=self.customer, customer_name='Test Customer', mobile='9876543210',
            fulfillment=Order.Fulfillment.TAKEAWAY, subtotal=100, delivery_charge=0, total=100,
        )
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        client = Client(enforce_csrf_checks=True)
        client.force_login(staff)
        response = client.post(reverse('admin:customer_order_accept', args=[order.pk]))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(client.post(reverse('admin:customer_order_print_submitted', args=[order.pk])).status_code, 403)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)
        self.assertIsNone(order.print_submitted_at)

    def test_delivery_receipt_includes_saved_pin_qr_and_bill(self):
        order = Order.objects.create(
            customer=self.customer, customer_name='Delivery Customer', mobile='9876543210',
            fulfillment=Order.Fulfillment.DELIVERY, address='House 10', city='Belagavi',
            pincode='590001', latitude=Decimal('15.860000'), longitude=Decimal('74.500000'),
            subtotal=150, delivery_charge=25, total=175,
        )
        OrderItem.objects.create(order=order, name='Test Dish', quantity=3, unit_price=50)
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        self.client.force_login(staff)
        response = self.client.get(reverse('admin:customer_order_print', args=[order.pk]))
        self.assertContains(response, f'data-order-id="{order.pk}"')
        for text in ('Friends Corner', 'Test Dish', 'Subtotal', 'Delivery cost', '₹150.00',
                     '₹25.00', '₹175.00', 'House 10', 'Scan for delivery location'):
            self.assertContains(response, text)
        self.assertEqual(
            response.context['location_url'],
            'https://www.google.com/maps/search/?api=1&query=15.860000,74.500000',
        )
        svg = ElementTree.fromstring(b64decode(response.context['location_qr']))
        self.assertEqual(svg.tag, '{http://www.w3.org/2000/svg}svg')
        self.assertIsNotNone(svg.find('{http://www.w3.org/2000/svg}path'))
        self.assertContains(response, 'data:image/svg+xml;base64,')

    def test_receipt_omits_qr_without_delivery_pin_including_zero_coordinates(self):
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        self.client.force_login(staff)
        for fulfillment, latitude, longitude, has_qr, warning in (
            (Order.Fulfillment.TAKEAWAY, Decimal('15'), Decimal('74'), False, False),
            (Order.Fulfillment.DELIVERY, None, Decimal('74'), False, True),
            (Order.Fulfillment.DELIVERY, Decimal('15'), None, False, True),
            (Order.Fulfillment.DELIVERY, Decimal('0'), Decimal('0'), True, False),
        ):
            with self.subTest(fulfillment=fulfillment, latitude=latitude, longitude=longitude):
                order = Order.objects.create(
                    customer=self.customer, customer_name='Customer', mobile='9876543210',
                    fulfillment=fulfillment, latitude=latitude, longitude=longitude,
                    subtotal=100, delivery_charge=0, total=100,
                )
                response = self.client.get(reverse('admin:customer_order_print', args=[order.pk]))
                self.assertEqual(bool(response.context['location_qr']), has_qr)
                self.assertEqual('No pinned location saved.' in response.content.decode(), warning)

    def test_direct_receipt_contains_totals_and_qr_graphics_for_delivery_only(self):
        order = Order.objects.create(
            customer=self.customer, customer_name='Delivery Customer', mobile='9876543210',
            fulfillment=Order.Fulfillment.DELIVERY, address='House 10', city='Belagavi',
            pincode='590001', latitude=Decimal('15.860000'), longitude=Decimal('74.500000'),
            subtotal=150, delivery_charge=25, total=175,
        )
        OrderItem.objects.create(order=order, name='Test Dish', quantity=3, unit_price=50)
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        self.client.force_login(staff)
        url = reverse('admin:customer_order_print', args=[order.pk])
        for paper in ('80',):
            with self.subTest(paper=paper):
                response = self.client.get(url, {'format': 'escpos', 'paper': paper})
                self.assertEqual(response.status_code, 200)
                data = b64decode(response.json()['data'], validate=True)
                for text in (b'Hotel Camp Friends Corner', b'Test Dish', b'50.00',
                             b'Rs. 150.00', b'Rs. 25.00', b'Rs. 175.00', b'House 10'):
                    self.assertIn(text, data)
                self.assertIn(b'\x1b*\x21', data)
                self.assertIn(b'Scan for delivery location', data)
                self.assertTrue(data.endswith(b'\x1dVB\x00'))
        order.fulfillment = Order.Fulfillment.TAKEAWAY
        order.save()
        data = b64decode(self.client.get(url, {'format': 'escpos'}).json()['data'])
        self.assertNotIn(b'\x1b*\x21', data)
        self.assertNotIn(b'House 10', data)
        self.assertEqual(self.client.get(url, {'format': 'escpos', 'paper': '99'}).status_code, 400)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)

    def test_direct_receipt_rejects_unsupported_text_without_corrupting_it(self):
        order = Order.objects.create(
            customer=self.customer, customer_name='Customer', mobile='9876543210',
            fulfillment=Order.Fulfillment.TAKEAWAY, subtotal=100, delivery_charge=0, total=100,
        )
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        self.client.force_login(staff)
        url = reverse('admin:customer_order_print', args=[order.pk])
        for name in ('Customer \u0905', 'Customer \x1b@'):
            with self.subTest(name=name):
                order.customer_name = name
                order.save()
                response = self.client.get(url, {'format': 'escpos'})
                self.assertEqual(response.status_code, 422)
                self.assertIn('no print job was sent', response.json()['error'])
                self.assertNotIn('data', response.json())
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(url, {'format': 'escpos'}).status_code, 302)
        viewer = User.objects.create_user('no-order-access', password='test-password', is_staff=True)
        self.client.force_login(viewer)
        self.assertEqual(self.client.get(url, {'format': 'escpos'}).status_code, 403)

    @patch('customer.views.get_menu_catalog', side_effect=ValueError('conflict'))
    def test_conflicting_menu_blocks_checkout(self, catalog):
        with self.assertLogs('customer.views', level='ERROR'):
            response = self.client.get(reverse('checkout'), follow=True)
        self.assertRedirects(response, reverse('cart'))
        self.assertContains(response, 'menu is temporarily unavailable')

    def test_staff_can_add_a_menu_item_through_admin(self):
        staff = User.objects.create_superuser('staff', 'staff@example.com', 'test-password')
        self.client.force_login(staff)
        category = MenuCategory.objects.get(name='DESSERTS')
        response = self.client.post(reverse('admin:customer_menuitem_add'), {
            'name': 'New Dessert', 'available': 'True', 'featured_position': '0',
            'variants-TOTAL_FORMS': '1', 'variants-INITIAL_FORMS': '0',
            'variants-MIN_NUM_FORMS': '1', 'variants-MAX_NUM_FORMS': '1000',
            'variants-0-label': '', 'variants-0-price': '99.00',
            'variants-0-position': '0', 'variants-0-available': 'on',
            'category_entries-TOTAL_FORMS': '1', 'category_entries-INITIAL_FORMS': '0',
            'category_entries-MIN_NUM_FORMS': '0', 'category_entries-MAX_NUM_FORMS': '1000',
            'category_entries-0-category': str(category.pk), 'category_entries-0-position': '0',
            '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(get_menu_catalog()['New Dessert'], Decimal('99.00'))
        self.assertContains(self.client.get(reverse('menu')), 'New Dessert')

    @override_settings(GOOGLE_MAPS_SERVER_API_KEY='server-key')
    @patch('customer.views.requests.post')
    def test_route_uses_editable_restaurant_location(self, post):
        hotel = HotelSettings.objects.get(pk=1)
        hotel.latitude, hotel.longitude = Decimal('15.9000000'), Decimal('74.6000000')
        hotel.save()
        post.return_value.json.return_value = {'routes': [{'distanceMeters': 1000}]}
        get_driving_distance_km(15.86, 74.5)
        self.assertEqual(post.call_args.kwargs['json']['origin']['location']['latLng'], {
            'latitude': 15.9, 'longitude': 74.6,
        })


class CounterOrderTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_superuser('counter-manager', 'manager@example.com', 'test-password')
        cls.table = DiningTable.objects.create(room=DiningRoom.objects.get(name='Family'), name='F1')
        cls.variant = MenuVariant.objects.get(item__name='Plain Rice')

    def setUp(self):
        self.client.force_login(self.manager)
        self.url = reverse('admin:customer_order_counter')

    def payload(self, **overrides):
        data = {
            'request_id': str(uuid4()), 'fulfillment': 'takeaway',
            'payment_status': 'unpaid', 'payment_method': 'cash',
            'items': json.dumps([{'id': self.variant.pk, 'quantity': 2, 'price': str(self.variant.price)}]),
            'kitchen_notes': 'Less spicy',
        }
        data.update(overrides)
        return data

    def submit(self, data):
        return self.client.post(self.url, data, HTTP_ACCEPT='application/json')

    def test_counter_screen_and_room_table_management(self):
        page = self.client.get(self.url)
        for text in ('counter-catalog', 'Takeaway', 'Unpaid / Cash', 'Paid / Cash', 'Paid / UPI'):
            self.assertContains(page, text)
        self.assertContains(page, 'class="counter-save" disabled>Print</button>')
        for field in ('customer_name', 'mobile', 'token_number', 'kitchen_notes'):
            self.assertNotContains(page, f'name="{field}"')
        self.assertNotContains(page, 'counter-subtotal')
        for text in ('Open tables', 'Room &amp; table', 'data-type="dine_in"', 'data-type="delivery"', 'Delivery details'):
            self.assertNotContains(page, text)
        self.assertContains(self.client.get(reverse('admin:index')), 'Counter orders + KOT')
        self.assertEqual(self.client.get(reverse('admin:customer_order_add')).status_code, 403)
        self.assertEqual(self.client.get('/admin/customer/diningtable/', follow=True).status_code, 404)
        self.assertEqual(self.client.get('/admin/customer/order/tables/').status_code, 410)

    def test_minimal_counter_orders_save_selected_payment_and_blank_optional_details(self):
        for status, method in (('unpaid', 'cash'), ('paid', 'cash'), ('paid', 'upi')):
            with self.subTest(payment=(status, method)):
                payload = self.payload(payment_status=status, payment_method=method)
                payload.pop('kitchen_notes')
                response = self.submit(payload)
                self.assertEqual(response.status_code, 201)
                order = Order.objects.get(order_number=response.json()['number'])
                self.assertEqual((order.payment_status, order.payment_method), (status, method))
                self.assertEqual(order.total, Decimal('180.00'))
                self.assertEqual(order.items.get().quantity, 2)
                for field in ('customer_name', 'mobile', 'token_number', 'kitchen_notes'):
                    self.assertEqual(getattr(order, field), '')

    def test_save_confirmed_order_and_print_kot_with_historical_table(self):
        response = self.submit(self.payload(subtotal='1', total='1', delivery_charge='500'))
        self.assertEqual(response.status_code, 201)
        order = Order.objects.get()
        self.assertIsNone(order.customer)
        self.assertEqual(order.created_by, self.manager)
        self.assertEqual(order.source, Order.Source.COUNTER)
        self.assertEqual(order.status, Order.Status.CONFIRMED)
        self.assertEqual(order.subtotal, Decimal('180.00'))
        self.assertEqual(order.total, Decimal('180.00'))
        self.assertEqual(order.items.get().quantity, 2)
        self.assertEqual(LogEntry.objects.get(object_id=str(order.pk)).user, self.manager)
        self.table.room.name = 'Renamed room'
        self.table.room.save()
        self.table.name = 'Renamed table'
        self.table.save()
        kot_url = response.json()['kot_url']
        page = self.client.get(kot_url)
        for text in ('KITCHEN ORDER TICKET', 'Less spicy', 'Plain Rice', '180.00'):
            self.assertContains(page, text)
        for paper in ('80',):
            data = b64decode(self.client.get(kot_url, {'format': 'escpos', 'paper': paper}).json()['data'])
            for text in (b'KITCHEN ORDER TICKET', b'Less spicy', b'90.00', b'Rs. 180.00'):
                self.assertIn(text, data)
        bill = self.client.get(reverse('admin:customer_order_print', args=[order.pk]))
        self.assertNotContains(bill, 'KITCHEN ORDER TICKET')
        self.assertNotContains(bill, 'Less spicy')
        self.assertEqual(self.client.get(reverse('admin:customer_order_pending_alerts')).json()['pending_ids'], [])
        self.assertEqual(Order.objects.count(), 1)

    def test_historical_delivery_bill_keeps_charge_and_optional_location_qr(self):
        for coordinates in ({}, {'latitude': '0.000000', 'longitude': '0.000000'}):
            with self.subTest(coordinates=coordinates):
                order = Order.objects.create(
                    source='counter', fulfillment='delivery', address='Counter delivery address',
                    subtotal=180, delivery_charge='27.50', total='207.50', **coordinates,
                )
                order.refresh_from_db()
                OrderItem.objects.create(order=order, name='Plain Rice', quantity=2, unit_price=90)
                self.assertIsNone(order.dining_table)
                self.assertEqual(order.table_label, '')
                self.assertEqual(order.total, Decimal('207.50'))
                self.assertIsNone(order.delivery_distance_km)
                page = self.client.get(reverse('admin:customer_order_print', args=[order.pk]))
                self.assertEqual(bool(page.context['location_qr']), bool(coordinates))
                self.assertContains(page, 'Counter delivery address')

    def test_takeaway_discards_stale_delivery_and_table_fields(self):
        response = self.submit(self.payload(
            fulfillment='takeaway', address='Old address', city='Old city', delivery_charge='500',
            latitude='15.000000', longitude='74.000000',
        ))
        self.assertEqual(response.status_code, 201)
        order = Order.objects.get()
        self.assertEqual(order.total, Decimal('180.00'))
        self.assertEqual(order.delivery_charge, 0)
        self.assertEqual(order.address, '')
        self.assertIsNone(order.latitude)
        self.assertIsNone(order.dining_table)

    def test_request_retry_does_not_duplicate_or_reprint_after_menu_changes(self):
        data = self.payload()
        first = self.submit(data)
        self.assertEqual(first.status_code, 201)
        self.variant.available = False
        self.variant.save()
        retry = self.submit(data)
        self.assertEqual(retry.status_code, 200)
        self.assertFalse(retry.json()['created'])
        self.assertEqual(first.json()['number'], retry.json()['number'])
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(OrderItem.objects.count(), 1)
        self.assertEqual(LogEntry.objects.filter(object_id=str(Order.objects.get().pk)).count(), 1)
        changed = self.submit({**data, 'kitchen_notes': 'Changed order'})
        self.assertEqual(changed.status_code, 409)
        self.assertEqual(Order.objects.count(), 1)
        other = User.objects.create_superuser('other-manager', 'other@example.com', 'test-password')
        self.client.force_login(other)
        self.assertEqual(self.submit(data).status_code, 403)

    def test_counter_validation_rejects_invalid_items_and_unavailable_menu(self):
        invalid_items = (
            [], None, [{'id': self.variant.pk, 'quantity': True, 'price': '90'}],
            [{'id': self.variant.pk, 'quantity': 100, 'price': '90'}],
            [{'id': self.variant.pk, 'quantity': 1, 'price': 'NaN'}],
            [{'id': self.variant.pk, 'quantity': 1, 'price': '1'}],
            [{'id': self.variant.pk, 'quantity': 1, 'price': '90'}] * 2,
            [{'id': self.variant.pk, 'quantity': 1, 'price': '90'}] * 51,
        )
        for items in invalid_items:
            with self.subTest(items=items):
                response = self.submit(self.payload(items=json.dumps(items)))
                self.assertEqual(response.status_code, 400)
                self.assertIn('Items:', response.json()['error'])
        for obj in (self.variant, self.variant.item, self.variant.item.categories.first()):
            with self.subTest(unavailable=type(obj).__name__):
                obj.available = False
                obj.save()
                self.assertEqual(self.submit(self.payload()).status_code, 400)
                obj.available = True
                obj.save()
        self.assertFalse(Order.objects.exists())

    def test_table_and_delivery_validation(self):
        cases = (
            {'fulfillment': 'dine_in'},
            {'mobile': '123'},
            {'fulfillment': 'delivery', 'address': 'House', 'delivery_charge': '0'},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                self.assertEqual(self.submit(self.payload(**overrides)).status_code, 400)
        self.assertFalse(Order.objects.exists())

    def test_total_limit_and_atomic_order_items(self):
        self.variant.price = Decimal('999999.99')
        self.variant.save()
        other = MenuVariant.objects.get(item__name='Chicken Dum Biryani')
        other.price = self.variant.price
        other.save()
        response = self.submit(self.payload(items=json.dumps([
            {'id': variant.pk, 'quantity': 99, 'price': str(variant.price)}
            for variant in (self.variant, other)
        ])))
        self.assertEqual(response.status_code, 400)
        self.assertIn('exceeds', response.json()['error'])
        self.assertFalse(Order.objects.exists())
        with patch('customer.admin.OrderItem.objects.bulk_create', side_effect=RuntimeError('Test item failure')):
            with self.assertRaises(RuntimeError):
                self.submit(self.payload())
        self.assertFalse(Order.objects.exists())

    def test_counter_permissions_and_csrf(self):
        from django.test import Client

        staff = User.objects.create_user('counter-staff', password='test-password', is_staff=True)
        self.client.force_login(staff)
        for permission in ('view_order', 'change_order'):
            staff.user_permissions.add(Permission.objects.get(codename=permission))
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.submit(self.payload()).status_code, 403)
        staff.user_permissions.add(Permission.objects.get(codename='add_order'))
        self.assertEqual(self.client.get(self.url).status_code, 200)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(staff)
        self.assertEqual(csrf_client.post(self.url, self.payload()).status_code, 403)
        self.assertFalse(Order.objects.exists())

    def test_takeaway_prints_immediately_to_counter(self):
        response = self.submit(self.payload())
        self.assertEqual(response.status_code, 201)
        order = Order.objects.get(order_number=response.json()['number'])
        self.assertFalse(order.table_open)
        self.assertEqual(response.json()['print_url'], reverse('admin:customer_order_print', args=[order.pk]))
        bill = self.client.get(response.json()['print_url'])
        self.assertEqual(bill.context['print_target'], 'counter')
        self.assertNotContains(bill, 'Delivery cost')

    def test_removed_table_workflow_rejects_new_orders_but_keeps_history(self):
        for overrides in ({'fulfillment':'dine_in'}, {'order_id':'1'}, {'dining_table':str(self.table.pk)}):
            self.assertEqual(self.submit(self.payload(**overrides)).status_code, 400)
        self.assertEqual(self.client.get(self.url, {'order':1}).status_code, 410)
        self.assertFalse(Order.objects.exists())
        old = Order.objects.create(
            source='counter', fulfillment='dine_in', dining_table=self.table,
            table_label=str(self.table), table_open=True, subtotal=90, delivery_charge=0, total=90,
        )
        OrderItem.objects.create(order=old, name='Plain Rice', quantity=1, unit_price=90)
        self.assertContains(self.client.get(reverse('admin:customer_order_change', args=[old.pk])), old.order_number)
        self.assertContains(self.client.get(reverse('admin:customer_order_print', args=[old.pk])), 'Plain Rice')
        old.refresh_from_db()
        self.assertTrue(old.table_open)

    def test_paid_upi_bill_layout_and_optional_receipt_details(self):
        hotel = HotelSettings.objects.get(pk=1)
        hotel.gstin = '29ABCDE1234F1Z5'
        hotel.save()
        response = self.submit(self.payload(payment_status='paid', payment_method='upi', token_number='162'))
        self.assertEqual(response.status_code, 201)
        order = Order.objects.get()
        self.assertEqual(order.payment_status, 'paid')
        self.assertEqual(order.payment_method, 'upi')
        url = response.json()['print_url']
        bill = self.client.get(url)
        for text in ('PAID', 'Paid via UPI', 'GSTIN: 29ABCDE1234F1Z5', 'Token No.: 162',
                     'Bill No.:', 'Cashier: counter-manager', 'No. Item', 'Price', 'Amount',
                     'Total Qty: 2', 'Grand Total', 'Thank You Visit Again..!!'):
            self.assertContains(bill, text)
        self.assertNotContains(bill, 'Gas Charge')
        self.assertNotContains(bill, 'paper-width')
        self.assertNotContains(bill, 'Printer settings')
        self.assertEqual(self.client.get(url, {'format':'escpos','paper':'58'}).status_code, 400)
        for paper, columns in (('80',48),):
            raw = b64decode(self.client.get(url, {'format':'escpos', 'paper':paper}).json()['data'])
            for text in (b'PAID\n', b'Paid via UPI', b'GSTIN:', b'Token No.: 162',
                         b'Total Qty: 2', b'Grand Total', b'Price', b'Amount'):
                self.assertIn(text, raw)
            self.assertTrue(raw.endswith(b'\x1dVB\x00'))
            text = raw.removesuffix(b'\x1dVB\x00').decode('cp858')
            for line in text.splitlines():
                plain = line.replace('\x1b@\x1bt\x13', '').replace('\x1ba\x01','').replace('\x1ba\x00','').replace('\x1bE\x01','').replace('\x1bE\x00','')
                self.assertLessEqual(len(plain), columns)

    def test_payment_update_and_blank_optional_fields(self):
        response = self.submit(self.payload())
        order = Order.objects.get()
        bill = self.client.get(response.json()['print_url'])
        self.assertContains(bill, 'UNPAID')
        self.assertContains(bill, 'Unpaid - Cash')
        self.assertNotContains(bill, 'GSTIN:')
        self.assertNotContains(bill, 'Token No.:')
        update = self.client.post(reverse('admin:customer_order_change', args=[order.pk]), {
            'status':'confirmed', 'payment_status':'paid', 'payment_method':'upi', 'token_number':'7',
            'items-TOTAL_FORMS':'1', 'items-INITIAL_FORMS':'1', 'items-0-id':str(order.items.get().pk),
            'items-MIN_NUM_FORMS':'0', 'items-MAX_NUM_FORMS':'1000', '_save':'Save',
        })
        self.assertEqual(update.status_code, 302)
        self.assertContains(self.client.get(response.json()['print_url']), 'Paid via UPI')
        for override in ({'payment_status':'other'}, {'payment_method':'card'}):
            self.assertEqual(self.submit(self.payload(**override)).status_code, 400)
