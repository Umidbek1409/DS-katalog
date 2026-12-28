import json
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from .models import Agent, Category, Customer, Order, Product, SiteSettings


# Test uchun collectstatic va sekin parol xeshlash shart emas
@override_settings(
    STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage',
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
)
class PrivateCatalogTests(TestCase):
    def setUp(self):
        User.objects.create_superuser('boss', '', 'boss-pass-1')
        user = User.objects.create_user('ali', password='ali-pass-1')
        self.agent = Agent.objects.create(name='Botir', phone='+998 90 111-22-33')
        self.customer = Customer.objects.create(user=user, name='Ali', phone='+998', agent=self.agent)
        self.product = Product.objects.create(
            category=Category.objects.create(name='C'), name='Olma', price=Decimal('1500'), image='products/x.jpg',
        )
        self.admin = Client()
        self.admin.login(username='boss', password='boss-pass-1')
        self.client.login(username='ali', password='ali-pass-1')

    def order(self, client=None, **changes):
        item = {'id': self.product.id, 'price': 1500, 'qty': 2, **changes}
        body = {'name': 'Ali', 'phone': '1', 'cart': [item]}
        return (client or self.client).post('/send-order/', json.dumps(body), content_type='application/json')

    def test_anonymous_sees_nothing(self):
        anon = Client()
        self.assertRedirects(anon.get('/'), '/login/?next=/')
        self.assertEqual(self.order(anon).status_code, 401)
        self.assertEqual(Order.objects.count(), 0)
        self.assertNotContains(anon.get('/login/'), 'Olma')

    def test_user_without_customer_profile_is_refused(self):
        User.objects.create_user('x', password='x-pass-123')
        c = Client()
        c.login(username='x', password='x-pass-123')
        self.assertEqual(c.get('/').status_code, 302)

    def test_login_flow_and_open_redirect(self):
        for next_url, target in (('/', '/'), ('https://evil.example/', '/')):
            c = Client()
            r = c.post('/login/', {'username': 'ali', 'password': 'ali-pass-1', 'next': next_url})
            self.assertEqual((r.status_code, r['Location']), (302, target))
        r = Client().post('/login/', {'username': 'ali', 'password': 'bad'})
        self.assertContains(r, 'role="alert"')

    def test_customer_sees_catalog_but_not_admin(self):
        self.assertContains(self.client.get('/'), 'Olma')
        for url in ('', 'customers/', 'agents/', 'orders/', 'settings/', 'products/'):
            self.assertRedirects(self.client.get('/admin-panel/' + url), '/admin-panel/login/')

    def test_order_is_saved_with_server_price(self):
        self.assertEqual(self.order().status_code, 200)
        order = Order.objects.get()
        self.assertEqual((order.customer, order.total), (self.customer, Decimal('3000')))
        self.assertContains(self.admin.get('/admin-panel/orders/'), '3 000 so')

    def test_tampered_or_stale_cart_is_refused(self):
        self.assertEqual(self.order(price=1).json()['error'], 'cart_changed')
        self.assertEqual(self.order(id=999).json()['error'], 'cart_changed')
        for qty in (0, -5, 'abc'):
            self.assertEqual(self.order(qty=qty).json()['error'], 'cart_invalid')
        Product.objects.update(is_available=False)
        self.assertEqual(self.order().json()['error'], 'cart_changed')
        self.assertEqual(Order.objects.count(), 0)

    def test_order_requires_csrf(self):
        c = Client(enforce_csrf_checks=True)
        c.login(username='ali', password='ali-pass-1')
        self.assertEqual(self.order(c).status_code, 403)

    def test_blocking_logs_customer_out(self):
        url = f'/admin-panel/customers/{self.customer.id}/toggle/'
        self.admin.post(url)
        self.assertEqual(self.client.get('/').status_code, 302)
        self.assertEqual(self.order().status_code, 401)
        self.assertFalse(Client().login(username='ali', password='ali-pass-1'))
        self.admin.post(url)
        self.assertTrue(Client().login(username='ali', password='ali-pass-1'))

    def test_admin_creates_and_edits_customer(self):
        data = {'name': 'Vali', 'phone': '2', 'username': 'vali', 'password': 'vali-pass-1', 'agent': self.agent.id}
        self.assertContains(self.admin.post('/admin-panel/customers/add/', data, follow=True), 'vali-pass-1')
        c = Client()
        self.assertTrue(c.login(username='vali', password='vali-pass-1'))
        self.assertEqual(c.get('/').status_code, 200)
        url = f"/admin-panel/customers/{Customer.objects.get(name='Vali').id}/edit/"
        self.admin.post(url, {**data, 'password': ''})
        self.assertEqual(c.get('/').status_code, 200)
        self.admin.post(url, {**data, 'password': 'new-pass-22'})
        self.assertEqual(c.get('/').status_code, 302)
        for bad in ({'username': 'ALI'}, {'username': 'a b'}, {'password': 'short'}, {'name': ''}, {'agent': ''}, {'agent': '999'}):
            before = User.objects.count()
            self.assertContains(self.admin.post('/admin-panel/customers/add/', {**data, 'username': 'new', **bad}), 'error-text')
            self.assertEqual(User.objects.count(), before)

    def test_order_status_and_admin_pages(self):
        self.order()
        order = Order.objects.get()
        self.admin.post(f'/admin-panel/orders/{order.id}/status/', {'status': 'done'})
        order.refresh_from_db()
        self.assertEqual(order.status, 'done')
        self.assertNotContains(self.admin.get('/admin-panel/orders/?status=new'), 'Olma')
        for url in ('', 'customers/', 'customers/add/', 'orders/', 'agents/', 'agents/add/', 'settings/', 'products/', 'categories/', 'jadval/'):
            self.assertEqual(self.admin.get('/admin-panel/' + url).status_code, 200, url)
        r = self.admin.post('/admin-panel/settings/', {'site_name': 'A', 'contact_info': 'B', 'admin_name': 'Boss', 'admin_phone': '7'})
        self.assertEqual(r.status_code, 302)

    def test_product_admin_actions(self):
        self.admin.post('/admin-panel/products/toggle-availability/', {'product_id': self.product.id, 'is_available': 'false'})
        self.assertFalse(Product.objects.get().is_available)
        self.admin.post(f'/admin-panel/archived/{self.product.id}/restore/')
        self.assertTrue(Product.objects.get().is_available)
        self.admin.post(f'/admin-panel/products/{self.product.id}/edit/', {
            'name': 'Olma', 'category': self.product.category_id, 'price': '2000', 'is_available': 'on',
        })
        self.assertEqual(Product.objects.get().price, Decimal('2000'))

    def test_media_is_private(self):
        self.assertEqual(Client().get('/media/products/x.jpg').status_code, 302)
        # Mijoz kira oladi, lekin bunday fayl yo'q
        self.assertEqual(self.client.get('/media/products/no-such-file.jpg').status_code, 404)

    def test_customer_sees_own_agent_and_admin_only(self):
        Agent.objects.create(name='Boshqa agent', phone='555')
        site = SiteSettings.get_settings()
        site.admin_name, site.admin_phone = 'Karim', '+998 71 000'
        site.save()
        page = self.client.get('/')
        for text in ('Botir', 'tel:+998901112233', 'Karim', 'tel:+99871000'):
            self.assertContains(page, text)
        self.assertNotContains(page, 'Boshqa agent')
        self.assertNotContains(Client().get('/login/'), 'Karim')

    def test_agent_crud(self):
        self.admin.post('/admin-panel/agents/add/', {'name': 'Dilshod', 'phone': '9'})
        agent = Agent.objects.get(name='Dilshod')
        self.assertContains(self.admin.post('/admin-panel/agents/add/', {'name': 'X', 'phone': ''}), 'error-text')
        self.admin.post(f'/admin-panel/agents/{agent.id}/edit/', {'name': 'Dilshod', 'phone': '10'})
        agent.refresh_from_db()
        self.assertEqual(agent.phone, '10')
        self.admin.post(f'/admin-panel/agents/{agent.id}/delete/')
        self.admin.post(f'/admin-panel/agents/{self.agent.id}/delete/')  # mijozi bor, o'chmaydi
        self.assertEqual(list(Agent.objects.all()), [self.agent])

    def test_order_keeps_its_agent(self):
        self.order()
        other = Agent.objects.create(name='Yangi agent', phone='5')
        self.customer.agent = other
        self.customer.save()
        self.order()
        self.assertEqual(list(Order.objects.order_by('id').values_list('agent_name', flat=True)), ['Botir', 'Yangi agent'])
        self.assertEqual(self.admin.get(f'/admin-panel/orders/?agent={other.id}').context['page'].paginator.count, 1)
        self.assertEqual(len(self.admin.get(f'/admin-panel/customers/?agent={self.agent.id}').context['customers']), 0)
        self.admin.post(f'/admin-panel/agents/{self.agent.id}/delete/')
        order = Order.objects.order_by('id').first()
        self.assertEqual((order.agent, order.agent_name), (None, 'Botir'))

    def test_customer_without_agent_still_works(self):
        Customer.objects.update(agent=None)
        self.assertEqual(self.client.get('/').status_code, 200)
        self.assertEqual(self.order().status_code, 200)
        self.assertContains(self.admin.get('/admin-panel/customers/?agent=none'), 'Biriktirilmagan')
