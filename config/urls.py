"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from apps.orders.views import protected_media

admin.site.site_header = f"{settings.SITE_NAME} · настройки"
admin.site.site_title = settings.SITE_NAME
admin.site.index_title = "Что настроить"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("apps.accounts.urls")),
    path("orders/", include("apps.orders.urls")),
    path("", include("apps.payments.urls")),
    path("", include("apps.audit.urls")),
    path("shifts/", include("apps.shifts.urls")),
    path("payroll/", include("apps.payroll.urls")),
    path("media/<path:path>", protected_media, name="media"),
]
