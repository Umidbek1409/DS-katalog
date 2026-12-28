"""
URL configuration for catalogue_web project.
"""

from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.views.static import serve
from catalog.decorators import customer_required

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('catalog.urls')),
    path('media/<path:path>', customer_required(serve), {'document_root': settings.MEDIA_ROOT}),
]
