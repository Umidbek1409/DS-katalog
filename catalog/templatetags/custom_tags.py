from django import template

register = template.Library()

@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary using a key"""
    return dictionary.get(key)

@register.filter
def attr(obj, name):
    """Get an attribute from an object"""
    return getattr(obj, name, '')


@register.simple_tag
def new_orders_count():
    from catalog.models import Order
    return Order.objects.filter(status='new').count()


@register.filter
def money(value):
    """1234567 -> 1 234 567"""
    return f'{value:,.0f}'.replace(',', ' ')


@register.filter
def tel(value):
    """+998 90 123-45-67 -> +998901234567 (tel: havolasi uchun)"""
    return ''.join(ch for ch in str(value) if ch in '+0123456789')
