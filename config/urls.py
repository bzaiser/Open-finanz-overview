"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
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
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth import views as auth_views

urlpatterns = [
    path('admin/login/', auth_views.LoginView.as_view(template_name='core/login.html')),
    path(getattr(settings, "ADMIN_URL", "admin/"), admin.site.urls),
    path('design-studio/', include('design_studio.urls')),
    path('ops/', include('ops_kit.urls')),
    path('domain/', include('domain_kit.urls')),
    path('calendar/', include('cal_kit.urls')),
    path('notifications/', include('notify_kit.urls')),
    path('i18n/', include('django.conf.urls.i18n')),
]

try:
    from ops_kit.runtime import get_runtime_urlpatterns
    urlpatterns += get_runtime_urlpatterns(settings.BASE_DIR, urlpatterns)
except ImportError:
    pass

urlpatterns += [
    path('', include('core.urls')),
    path('finance/', include('finance.urls')),
]

from django.urls import re_path
from django.views.static import serve

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
else:
    urlpatterns += [
        re_path(f'^{settings.MEDIA_URL.lstrip("/")}(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
    ]

