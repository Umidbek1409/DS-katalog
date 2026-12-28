from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.http import JsonResponse
from django.shortcuts import redirect


def admin_required(view_func):
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.is_superuser:
            return redirect('admin_login')
        return view_func(request, *args, **kwargs)
    return _wrapped_view


def has_catalog_access(user):
    """Katalog faqat admin va admin ochgan mijozlar uchun."""
    return user.is_authenticated and (user.is_superuser or hasattr(user, 'customer'))


def customer_required(view_func):
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if not has_catalog_access(request.user):
            return redirect_to_login(request.get_full_path())
        return view_func(request, *args, **kwargs)
    return _wrapped_view


def customer_required_api(view_func):
    """JSON manzillar uchun: login sahifasi o'rniga 401 qaytaradi."""
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if not has_catalog_access(request.user):
            return JsonResponse({'error': 'login_required'}, status=401)
        return view_func(request, *args, **kwargs)
    return _wrapped_view
