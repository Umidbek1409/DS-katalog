import os
import shutil
import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib import messages
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django.conf import settings
from django.db.models import Count, Case, When, IntegerField, Q
from django.utils import timezone
from django.utils.crypto import get_random_string
from django.utils.http import url_has_allowed_host_and_scheme
from datetime import timedelta
from django.utils.dateparse import parse_datetime
from .models import Agent, Category, Customer, DailySchedule, Order, OrderItem, Product, SiteSettings
from .decorators import admin_required, customer_required, customer_required_api, has_catalog_access


def customer_login(request):
    if has_catalog_access(request.user):
        return redirect('index')
    next_url = request.POST.get('next') or request.GET.get('next', '')
    if not url_has_allowed_host_and_scheme(next_url, {request.get_host()}, request.is_secure()):
        next_url = '/'
    error = ''
    if request.method == 'POST':
        user = authenticate(
            request,
            username=request.POST.get('username', '').strip(),
            password=request.POST.get('password', ''),
        )
        if user is not None and has_catalog_access(user):
            login(request, user)
            return redirect(next_url)
        error = "Login yoki parol noto'g'ri"
    return render(request, 'catalog/login.html', {
        'site_settings': SiteSettings.get_settings(),
        'next': next_url,
        'error': error,
    })


@require_POST
def customer_logout(request):
    logout(request)
    return redirect('customer_login')


@customer_required
def index(request):
    categories = Category.objects.filter(products__isnull=False).distinct().order_by('order', 'name')
    products = Product.objects.filter(is_available=True).select_related('category').annotate(
        new_priority=Case(
            When(is_new=True, new_badge_enabled=True, new_until__gt=timezone.now(), then=0),
            default=1,
            output_field=IntegerField()
        )
    ).order_by('new_priority', 'order', 'name')
    site_settings = SiteSettings.get_settings()
    return render(request, 'catalog/index.html', {
        'categories': categories,
        'products': products,
        'site_settings': site_settings,
        'customer': getattr(request.user, 'customer', None),
    })


class CartError(Exception):
    """Savat bo'sh, noto'g'ri yoki katalogdagi holatga mos emas."""


def build_order_items(cart):
    """Savatni bazadagi mahsulotlar bilan solishtirib, OrderItem ro'yxatini qaytaradi.

    Mijoz ko'rgan narx eskirgan bo'lsa buyurtma qabul qilinmaydi.
    """
    quantities, seen_prices = {}, {}
    try:
        for item in cart:
            product_id, qty = int(item['id']), int(item['qty'])
            if not 1 <= qty <= 100000:
                raise CartError('cart_invalid')
            quantities[product_id] = quantities.get(product_id, 0) + qty
            seen_prices[product_id] = Decimal(str(item['price']))
    except (KeyError, TypeError, ValueError, InvalidOperation):
        raise CartError('cart_invalid')
    if not quantities:
        raise CartError('cart_invalid')

    products = Product.objects.filter(is_available=True).in_bulk(quantities)
    items = []
    for product_id, qty in quantities.items():
        product = products.get(product_id)
        if product is None:
            raise CartError('cart_changed')
        # Katalogda narx butun songa yaxlitlab ko'rsatiladi
        price = product.price.quantize(Decimal(1), rounding=ROUND_HALF_UP)
        if price != seen_prices[product_id]:
            raise CartError('cart_changed')
        items.append(OrderItem(product=product, name=product.name, price=price, qty=qty))
    return items


@customer_required_api
def send_order(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)
    
    try:
        data = json.loads(request.body)
        name = str(data.get('name', '')).strip()[:200]
        phone = str(data.get('phone', '')).strip()[:50]
        comment = str(data.get('comment', '')).strip()[:2000]
        if not name or not phone:
            return JsonResponse({'error': 'fields_required'}, status=400)
        items = build_order_items(data.get('cart', []))

        customer = getattr(request.user, 'customer', None)
        agent = customer.agent if customer else None
        with transaction.atomic():
            order = Order.objects.create(
                customer=customer, agent=agent, agent_name=agent.name if agent else '',
                name=name, phone=phone, comment=comment,
                total=sum(item.subtotal for item in items),
            )
            for item in items:
                item.order = order
            OrderItem.objects.bulk_create(items)
        return JsonResponse({'success': True, 'order_id': order.id})

    except CartError as e:
        return JsonResponse({'error': str(e)}, status=409)
    except (ValueError, AttributeError):
        return JsonResponse({'error': 'bad_request'}, status=400)


@admin_required
def admin_dashboard(request):
    total_categories = Category.objects.count()
    total_products = Product.objects.count()
    available_products = Product.objects.filter(is_available=True).count()
    return render(request, 'admin_panel/dashboard.html', {
        'total_categories': total_categories,
        'total_products': total_products,
        'available_products': available_products,
        'total_customers': Customer.objects.filter(user__is_active=True).count(),
        'new_orders': Order.objects.filter(status='new').count(),
    })


def admin_login_view(request):
    if request.user.is_authenticated and request.user.is_superuser:
        return redirect('admin_dashboard')
    if request.method == 'POST':
        username = request.POST.get('username', '')
        password = request.POST.get('password', '')
        user = authenticate(request, username=username, password=password)
        if user is not None and user.is_superuser:
            login(request, user)
            return redirect('admin_dashboard')
        else:
            messages.error(request, 'Login yoki parol noto\'g\'ri')
    return render(request, 'admin_panel/login.html')


@admin_required
def admin_logout_view(request):
    logout(request)
    return redirect('admin_login')


@admin_required
def category_list(request):
    categories = Category.objects.annotate(product_count=Count('products')).order_by('order', 'name')
    return render(request, 'admin_panel/category_list.html', {'categories': categories})


@admin_required
def category_add(request):
    errors = {}
    name = ''
    order = '0'
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        order = request.POST.get('order', '0')
        image = request.FILES.get('image')
        if not name:
            errors['name'] = 'Kategoriya nomi majburiy'
        if errors:
            return render(request, 'admin_panel/category_form.html', {
                'category': None, 'errors': errors, 'name': name, 'order': order,
            })
        category = Category(name=name, order=int(order) if order else 0, image=image)
        category.save()
        messages.success(request, f'"{name}" kategoriyasi muvaffaqiyatli qo\'shildi')
        return redirect('admin_category_list')
    return render(request, 'admin_panel/category_form.html', {
        'category': None, 'errors': errors,
    })


@admin_required
def category_edit(request, category_id):
    category = get_object_or_404(Category, id=category_id)
    errors = {}
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        order = request.POST.get('order', '0')
        image = request.FILES.get('image')
        if not name:
            errors['name'] = 'Kategoriya nomi majburiy'
        if errors:
            return render(request, 'admin_panel/category_form.html', {
                'category': category, 'errors': errors, 'name': name, 'order': order,
            })
        category.name = name
        category.order = int(order) if order else 0
        if image:
            category.image = image
        category.save()
        messages.success(request, f'"{name}" kategoriyasi yangilandi')
        return redirect('admin_category_list')
    return render(request, 'admin_panel/category_form.html', {
        'category': category, 'errors': errors,
    })


@require_POST
@admin_required
def category_delete(request, category_id):
    category = get_object_or_404(Category, id=category_id)
    name = category.name
    category.delete()
    messages.success(request, f'"{name}" kategoriyasi o\'chirildi')
    return redirect('admin_category_list')


@admin_required
def product_list(request):
    categories = Category.objects.order_by('order', 'name')
    category_filter = request.GET.get('category', '')
    products = Product.objects.select_related('category').order_by('category__order', 'order', 'name')
    if category_filter:
        products = products.filter(category_id=category_filter)
    return render(request, 'admin_panel/product_list.html', {
        'products': products,
        'categories': categories,
        'selected_category': category_filter,
    })


@admin_required
def product_add(request):
    categories = Category.objects.order_by('order', 'name')
    errors = {}
    name = ''
    category_id = ''
    price = ''
    description = ''
    order = '0'
    is_available = False
    is_new = False
    new_badge_enabled = True
    new_until = ''
    units_per_box = '1'
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        category_id = request.POST.get('category', '')
        price = request.POST.get('price', '')
        description = request.POST.get('description', '').strip()
        image = request.FILES.get('image')
        is_available = request.POST.get('is_available') == 'on'
        is_new = request.POST.get('is_new') == 'on'
        new_badge_enabled = request.POST.get('new_badge_enabled') == 'on'
        new_until = request.POST.get('new_until', '')
        order = request.POST.get('order', '0')
        units_per_box = request.POST.get('units_per_box', '1')
        if not name:
            errors['name'] = 'Mahsulot nomi majburiy'
        if not category_id:
            errors['category'] = 'Kategoriya tanlang'
        if not price:
            errors['price'] = 'Narx majburiy'
        if not image:
            errors['image'] = 'Rasm yuklash majburiy'
        if errors:
            return render(request, 'admin_panel/product_form.html', {
                'product': None, 'categories': categories, 'errors': errors,
                'name': name, 'category_id': category_id, 'price': price,
                'description': description, 'order': order, 'is_available': is_available,
                'is_new': is_new, 'new_badge_enabled': new_badge_enabled,
                'new_until': new_until, 'units_per_box': units_per_box,
            })
        product = Product(
            name=name, category_id=int(category_id), price=Decimal(price),
            description=description, image=image, is_available=is_available,
            order=int(order) if order else 0,
            is_new=is_new, new_badge_enabled=new_badge_enabled,
            units_per_box=int(units_per_box) if units_per_box else 1,
        )
        if is_new:
            if new_until:
                product.new_until = parse_datetime(new_until)
            else:
                product.new_until = timezone.now() + timedelta(days=7)
        else:
            product.new_until = None
        product.save()
        messages.success(request, f'"{name}" mahsuloti muvaffaqiyatli qo\'shildi')
        return redirect('admin_product_list')
    return render(request, 'admin_panel/product_form.html', {
        'product': None, 'categories': categories, 'errors': errors,
        'is_new': is_new, 'new_badge_enabled': new_badge_enabled,
        'new_until': new_until, 'units_per_box': units_per_box,
    })


@admin_required
def product_edit(request, product_id):
    product = get_object_or_404(Product, id=product_id)
    categories = Category.objects.order_by('order', 'name')
    errors = {}
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        category_id = request.POST.get('category', '')
        price = request.POST.get('price', '')
        description = request.POST.get('description', '').strip()
        image = request.FILES.get('image')
        is_available = request.POST.get('is_available') == 'on'
        is_new = request.POST.get('is_new') == 'on'
        new_badge_enabled = request.POST.get('new_badge_enabled') == 'on'
        new_until = request.POST.get('new_until', '')
        order = request.POST.get('order', '0')
        units_per_box = request.POST.get('units_per_box', '1')
        if not name:
            errors['name'] = 'Mahsulot nomi majburiy'
        if not category_id:
            errors['category'] = 'Kategoriya tanlang'
        if not price:
            errors['price'] = 'Narx majburiy'
        if errors:
            return render(request, 'admin_panel/product_form.html', {
                'errors': errors, 'categories': categories, 'product': product,
                'name': name, 'category_id': category_id, 'price': price,
                'description': description, 'order': order, 'is_available': is_available,
                'is_new': is_new, 'new_badge_enabled': new_badge_enabled,
                'new_until': new_until, 'units_per_box': units_per_box,
            })
        old_price = product.price
        new_price = Decimal(price)
        price_changed = (old_price != new_price)
        product.name = name
        product.category_id = int(category_id)
        if price_changed:
            product.previous_price = old_price
            product.price_changed_at = timezone.now()
        product.price = new_price
        product.description = description
        product.is_available = is_available
        product.order = int(order) if order else 0
        product.is_new = is_new
        product.new_badge_enabled = new_badge_enabled
        product.units_per_box = int(units_per_box) if units_per_box else 1
        if is_new:
            if new_until:
                product.new_until = parse_datetime(new_until)
            else:
                product.new_until = timezone.now() + timedelta(days=7)
        else:
            product.new_until = None
        if image:
            product.image = image
        product.save()
        messages.success(request, f'"{name}" mahsuloti yangilandi')
        return redirect('admin_product_list')
    return render(request, 'admin_panel/product_form.html', {
        'product': product, 'categories': categories, 'errors': errors,
        'is_new': product.is_new, 'new_badge_enabled': product.new_badge_enabled,
        'new_until': product.new_until, 'units_per_box': product.units_per_box,
    })


@require_POST
@admin_required
def product_delete(request, product_id):
    product = get_object_or_404(Product, id=product_id)
    name = product.name
    product.delete()
    messages.success(request, f'"{name}" mahsuloti o\'chirildi')
    return redirect('admin_product_list')


@require_POST
@admin_required
def product_move_image(request, product_id):
    product = get_object_or_404(Product, id=product_id)
    target_category_id = request.POST.get('target_category')
    if not target_category_id:
        return JsonResponse({'success': False, 'error': 'Kategoriya tanlanmagan'})
    target_category = get_object_or_404(Category, id=target_category_id)
    if not product.image:
        return JsonResponse({'success': False, 'error': 'Mahsulotda rasm yo\'q'})
    source_path = product.image.path
    if not os.path.exists(source_path):
        return JsonResponse({'success': False, 'error': 'Rasm fayli topilmadi'})
    ext = os.path.splitext(source_path)[1]
    filename = f'category_{target_category.slug}{ext}'
    target_path = os.path.join(settings.MEDIA_ROOT, 'categories', filename)
    os.makedirs(os.path.dirname(target_path), exist_ok=True)
    shutil.copy2(source_path, target_path)
    relative_path = os.path.join('categories', filename)
    target_category.image = relative_path
    target_category.save()
    return JsonResponse({'success': True, 'message': f'Rasm "{target_category.name}" kategoriyasiga ko\'chirildi'})


@admin_required
def update_product_order(request):
    if request.method == 'POST':
        data = json.loads(request.body)
        for item in data.get('orders', []):
            Product.objects.filter(pk=item['id']).update(order=item['order'])
        return JsonResponse({'success': True})
    return JsonResponse({'error': 'Method not allowed'}, status=405)


@admin_required
def admin_settings(request):
    site_settings = SiteSettings.get_settings()
    errors = {}
    if request.method == 'POST':
        site_name = request.POST.get('site_name', '').strip()
        contact_info = request.POST.get('contact_info', '').strip()
        admin_name = request.POST.get('admin_name', '').strip()
        admin_phone = request.POST.get('admin_phone', '').strip()
        if not admin_name or len(admin_name) > 200:
            errors['admin_name'] = 'Admin ismini kiriting (200 belgigacha)'
        if not admin_phone or len(admin_phone) > 50:
            errors['admin_phone'] = 'Admin telefonini kiriting (50 belgigacha)'
        if not site_name:
            errors['site_name'] = 'Sayt nomi majburiy'
        if not contact_info:
            errors['contact_info'] = "Bog'lanish ma'lumoti majburiy"
        if errors:
            return render(request, 'admin_panel/settings.html', {
                'site_settings': site_settings,
                'errors': errors,
                'site_name': site_name,
                'contact_info': contact_info,
                'admin_name': admin_name,
                'admin_phone': admin_phone,
            })
        site_settings.site_name = site_name
        site_settings.contact_info = contact_info
        site_settings.admin_name = admin_name
        site_settings.admin_phone = admin_phone
        site_settings.save()
        messages.success(request, 'Sozlamalar muvaffaqiyatli yangilandi')
        return redirect('admin_settings')
    return render(request, 'admin_panel/settings.html', {
        'site_settings': site_settings,
        'errors': {},
    })


@admin_required
def admin_jadval(request):
    # Get or create schedule entries for all days of the week
    days_of_week = [0, 1, 2, 3, 4, 5, 6]  # Monday to Sunday
    day_names = {
        0: 'Dushanba',
        1: 'Seshanba',
        2: 'Chorshanba',
        3: 'Payshanba',
        4: 'Juma',
        5: 'Shanba',
        6: 'Yakshanba'
    }

    # Prepare list of day data for the template
    days_data = []
    for day in days_of_week:
        obj, created = DailySchedule.objects.get_or_create(
            day_of_week=day,
            defaults={'region1': '', 'region2': '', 'region3': ''}
        )
        days_data.append({
            'day_num': day,
            'day_name': day_names[day],
            'region1': obj.region1 or '',
            'region2': obj.region2 or '',
            'region3': obj.region3 or '',
        })

    if request.method == 'POST':
        for day in days_of_week:
            schedule_obj = DailySchedule.objects.get(day_of_week=day)
            schedule_obj.region1 = request.POST.get(f'region1_{day}', '').strip() or None
            schedule_obj.region2 = request.POST.get(f'region2_{day}', '').strip() or None
            schedule_obj.region3 = request.POST.get(f'region3_{day}', '').strip() or None
            schedule_obj.save()

        messages.success(request, 'Jadval muvaffaqiyatli saqlandi')
        return redirect('admin_jadval')

    return render(request, 'admin_panel/jadval.html', {
        'days_data': days_data,
    })


@require_POST
@admin_required
def toggle_product_availability(request):
    product_id = request.POST.get('product_id')
    is_available = request.POST.get('is_available') == 'true'
    product = get_object_or_404(Product, id=product_id)
    product.is_available = is_available
    product.save()
    return JsonResponse({'success': True})


@admin_required
def archived_products(request):
    categories = Category.objects.order_by('order', 'name').annotate(
        total_products_count=Count('products'),
        available_count=Count('products', filter=Q(products__is_available=True)),
    )
    category_filter = request.GET.get('category', '')

    if category_filter:
        filtered_products = Product.objects.filter(category_id=category_filter, is_available=False).select_related('category').order_by('category__order', 'order', 'name')
        stats = Product.objects.filter(category_id=category_filter).aggregate(
            total=Count('id'),
            available=Count('id', filter=Q(is_available=True)),
        )
        catalog_name = categories.get(id=category_filter).name if categories.filter(id=category_filter).exists() else 'Noma\'lum'
    else:
        filtered_products = Product.objects.filter(is_available=False).select_related('category').order_by('category__order', 'order', 'name')
        stats = Product.objects.aggregate(
            total=Count('id'),
            available=Count('id', filter=Q(is_available=True)),
        )
        catalog_name = 'Barchasi'

    total_products = stats['total'] or 0
    available_products = stats['available'] or 0
    out_of_stock_count = total_products - available_products
    out_of_stock_percent = round((out_of_stock_count / total_products * 100) if total_products > 0 else 0, 1)

    return render(request, 'admin_panel/archived_products.html', {
        'products': filtered_products,
        'categories': categories,
        'selected_category': category_filter,
        'catalog_name': catalog_name,
        'total_products': total_products,
        'available_products': available_products,
        'out_of_stock_count': out_of_stock_count,
        'out_of_stock_percent': out_of_stock_percent,
    })


@admin_required
def archived_stats_api(request):
    category_filter = request.GET.get('category', '')

    if category_filter:
        stats = Product.objects.filter(category_id=category_filter).aggregate(
            total=Count('id'),
            available=Count('id', filter=Q(is_available=True)),
        )
        try:
            catalog_name = Category.objects.get(id=category_filter).name
        except Category.DoesNotExist:
            catalog_name = 'Noma\'lum'
    else:
        stats = Product.objects.aggregate(
            total=Count('id'),
            available=Count('id', filter=Q(is_available=True)),
        )
        catalog_name = 'Barchasi'

    total = stats['total'] or 0
    available = stats['available'] or 0
    out_of_stock = total - available
    out_of_stock_percent = round((out_of_stock / total * 100) if total > 0 else 0, 1)

    return JsonResponse({
        'catalog_name': catalog_name,
        'total_products': total,
        'available_products': available,
        'out_of_stock_count': out_of_stock,
        'out_of_stock_percent': out_of_stock_percent,
    })


@require_POST
@admin_required
def restore_product(request, product_id):
    product = get_object_or_404(Product, id=product_id)
    product.is_available = True
    product.save()
    messages.success(request, f'"{product.name}" mahsuloti qayta tiklandi')
    return redirect('admin_archived_products')


def generate_password():
    # O'xshash belgilar (0/o, 1/l/i) ishlatilmaydi
    return get_random_string(10, 'abcdefghjkmnpqrstuvwxyz23456789')


def filter_by_agent(request, queryset):
    """?agent=<id> bo'yicha filtr; 'none' - agenti yo'qlar."""
    value = request.GET.get('agent', '')
    if value == 'none':
        return queryset.filter(agent=None), value
    if value.isdecimal():
        return queryset.filter(agent_id=int(value)), value
    return queryset, ''


@admin_required
def customer_list(request):
    customers = Customer.objects.select_related('user', 'agent').annotate(order_count=Count('orders'))
    customers, selected_agent = filter_by_agent(request, customers)
    return render(request, 'admin_panel/customer_list.html', {
        'customers': customers,
        'agents': Agent.objects.all(),
        'selected_agent': selected_agent,
    })


def customer_form(request, customer=None):
    errors = {}
    if request.method == 'POST':
        values = {key: request.POST.get(key, '').strip() for key in ('name', 'phone', 'username', 'password', 'agent')}
        agent = Agent.objects.filter(pk=values['agent']).first() if values['agent'].isdecimal() else None
        user = customer.user if customer else User()
        if not values['name']:
            errors['name'] = 'Mijoz ismi majburiy'
        elif len(values['name']) > 200:
            errors['name'] = 'Ism juda uzun'
        if len(values['phone']) > 50:
            errors['phone'] = 'Telefon raqami juda uzun'
        if agent is None:
            errors['agent'] = "Mas'ul agentni tanlang"
        try:
            User._meta.get_field('username').clean(values['username'], user)
        except ValidationError:
            errors['username'] = "Login majburiy: faqat harf, raqam va @ . + - _ belgilari"
        else:
            if User.objects.filter(username__iexact=values['username']).exclude(pk=user.pk).exists():
                errors['username'] = 'Bu login band'
        if values['password'] or not customer:
            if len(values['password']) < 8:
                errors['password'] = "Parol kamida 8 ta belgidan iborat bo'lsin"
        if not errors:
            user.username = values['username']
            if values['password']:
                user.set_password(values['password'])
            with transaction.atomic():
                user.save()
                Customer.objects.update_or_create(
                    user=user, defaults={'name': values['name'], 'phone': values['phone'], 'agent': agent},
                )
            text = f'"{values["name"]}" saqlandi. Login: {values["username"]}'
            if values['password']:
                text += f' | Parol: {values["password"]} (mijozga yuboring, u qayta ko\'rsatilmaydi)'
            messages.success(request, text)
            return redirect('admin_customer_list')
    elif customer:
        values = {
            'name': customer.name, 'phone': customer.phone, 'username': customer.user.username,
            'password': '', 'agent': str(customer.agent_id or ''),
        }
    else:
        values = {'name': '', 'phone': '', 'username': '', 'password': generate_password(), 'agent': ''}
    return render(request, 'admin_panel/customer_form.html', {
        'customer': customer, 'values': values, 'errors': errors,
        'suggested_password': generate_password(),
        'agents': Agent.objects.all(),
    })


@admin_required
def customer_add(request):
    return customer_form(request)


@admin_required
def customer_edit(request, customer_id):
    return customer_form(request, get_object_or_404(Customer.objects.select_related('user'), id=customer_id))


@require_POST
@admin_required
def customer_toggle(request, customer_id):
    """Bloklash / blokdan chiqarish. Bloklangan mijoz saytdan darhol chiqariladi."""
    customer = get_object_or_404(Customer.objects.select_related('user'), id=customer_id)
    customer.user.is_active = not customer.user.is_active
    customer.user.save(update_fields=['is_active'])
    state = 'blokdan chiqarildi' if customer.user.is_active else 'bloklandi'
    messages.success(request, f'"{customer.name}" {state}')
    return redirect('admin_customer_list')


@admin_required
def order_list(request):
    status = request.GET.get('status', '')
    orders = Order.objects.select_related('customer__user').prefetch_related('items')
    if status in dict(Order.STATUS_CHOICES):
        orders = orders.filter(status=status)
    else:
        status = ''
    orders, selected_agent = filter_by_agent(request, orders)
    return render(request, 'admin_panel/order_list.html', {
        'page': Paginator(orders, 30).get_page(request.GET.get('page')),
        'statuses': Order.STATUS_CHOICES,
        'selected_status': status,
        'agents': Agent.objects.all(),
        'selected_agent': selected_agent,
    })


@require_POST
@admin_required
def order_status(request, order_id):
    order = get_object_or_404(Order, id=order_id)
    status = request.POST.get('status', '')
    if status in dict(Order.STATUS_CHOICES):
        order.status = status
        order.save(update_fields=['status'])
        messages.success(request, f'#{order.id} buyurtma: {order.get_status_display()}')
    return redirect('admin_order_list')


@admin_required
def agent_list(request):
    agents = Agent.objects.annotate(
        customer_count=Count('customers', distinct=True),
        order_count=Count('orders', distinct=True),
        new_order_count=Count('orders', filter=Q(orders__status='new'), distinct=True),
    )
    return render(request, 'admin_panel/agent_list.html', {'agents': agents})


def agent_form(request, agent=None):
    errors = {}
    values = {'name': agent.name if agent else '', 'phone': agent.phone if agent else ''}
    if request.method == 'POST':
        values = {key: request.POST.get(key, '').strip() for key in ('name', 'phone')}
        if not values['name'] or len(values['name']) > 200:
            errors['name'] = 'Agent ismini kiriting (200 belgigacha)'
        if not values['phone'] or len(values['phone']) > 50:
            errors['phone'] = 'Telefon raqamini kiriting (50 belgigacha)'
        if not errors:
            agent = agent or Agent()
            agent.name, agent.phone = values['name'], values['phone']
            agent.save()
            messages.success(request, f'"{agent.name}" saqlandi')
            return redirect('admin_agent_list')
    return render(request, 'admin_panel/agent_form.html', {'agent': agent, 'values': values, 'errors': errors})


@admin_required
def agent_add(request):
    return agent_form(request)


@admin_required
def agent_edit(request, agent_id):
    return agent_form(request, get_object_or_404(Agent, id=agent_id))


@require_POST
@admin_required
def agent_delete(request, agent_id):
    agent = get_object_or_404(Agent, id=agent_id)
    if agent.customers.exists():
        messages.error(request, f'"{agent.name}" ga mijozlar biriktirilgan. Avval ularni boshqa agentga o\'tkazing')
    else:
        agent.delete()
        messages.success(request, f'"{agent.name}" o\'chirildi')
    return redirect('admin_agent_list')
