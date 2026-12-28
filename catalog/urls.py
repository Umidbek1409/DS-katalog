from django.urls import path
from . import views

urlpatterns = [
    path('', views.index, name='index'),
    path('login/', views.customer_login, name='customer_login'),
    path('logout/', views.customer_logout, name='customer_logout'),

    path('admin-panel/', views.admin_dashboard, name='admin_dashboard'),
    path('admin-panel/login/', views.admin_login_view, name='admin_login'),
    path('admin-panel/logout/', views.admin_logout_view, name='admin_logout'),

    path('admin-panel/categories/', views.category_list, name='admin_category_list'),
    path('admin-panel/categories/add/', views.category_add, name='admin_category_add'),
    path('admin-panel/categories/<int:category_id>/edit/', views.category_edit, name='admin_category_edit'),
    path('admin-panel/categories/<int:category_id>/delete/', views.category_delete, name='admin_category_delete'),

    path('admin-panel/products/', views.product_list, name='admin_product_list'),
    path('admin-panel/products/add/', views.product_add, name='admin_product_add'),
    path('admin-panel/products/<int:product_id>/edit/', views.product_edit, name='admin_product_edit'),
    path('admin-panel/products/<int:product_id>/delete/', views.product_delete, name='admin_product_delete'),
    path('admin-panel/products/<int:product_id>/move-image/', views.product_move_image, name='admin_product_move_image'),
    path('admin-panel/products/update-order/', views.update_product_order, name='admin_product_update_order'),
    path('admin-panel/products/toggle-availability/', views.toggle_product_availability, name='admin_toggle_product_availability'),
    path('admin-panel/archived/', views.archived_products, name='admin_archived_products'),
    path('admin-panel/archived/<int:product_id>/restore/', views.restore_product, name='admin_restore_product'),
    path('admin-panel/api/archived-stats/', views.archived_stats_api, name='admin_archived_stats_api'),
    path('admin-panel/customers/', views.customer_list, name='admin_customer_list'),
    path('admin-panel/customers/add/', views.customer_add, name='admin_customer_add'),
    path('admin-panel/customers/<int:customer_id>/edit/', views.customer_edit, name='admin_customer_edit'),
    path('admin-panel/customers/<int:customer_id>/toggle/', views.customer_toggle, name='admin_customer_toggle'),
    path('admin-panel/agents/', views.agent_list, name='admin_agent_list'),
    path('admin-panel/agents/add/', views.agent_add, name='admin_agent_add'),
    path('admin-panel/agents/<int:agent_id>/edit/', views.agent_edit, name='admin_agent_edit'),
    path('admin-panel/agents/<int:agent_id>/delete/', views.agent_delete, name='admin_agent_delete'),
    path('admin-panel/orders/', views.order_list, name='admin_order_list'),
    path('admin-panel/orders/<int:order_id>/status/', views.order_status, name='admin_order_status'),
    path('admin-panel/settings/', views.admin_settings, name='admin_settings'),
    path('admin-panel/jadval/', views.admin_jadval, name='admin_jadval'),
    path('send-order/', views.send_order, name='send_order'),
]
