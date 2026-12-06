"""
URL Configuration for Easy IELTS Backend.
"""

from django.contrib import admin
from django.urls import path, include, re_path
from rest_framework import permissions
from drf_yasg.views import get_schema_view
from drf_yasg import openapi
from django_app.features.chatgpt_practice import oauth as chatgpt_oauth

schema_view = get_schema_view(
    openapi.Info(
        title="Easy English API",
        default_version='v1',
        description="Comprehensive API documentation for Easy English Django backend services.",
        contact=openapi.Contact(email="support@easyenglish.local"),
        license=openapi.License(name="MIT License"),
    ),
    public=True,
    permission_classes=(permissions.AllowAny,),
)

urlpatterns = [
    path('.well-known/oauth-authorization-server', chatgpt_oauth.metadata),
    path('admin/', admin.site.urls),
    path('', include('django_app.urls')),
    re_path(r'^swagger(?P<format>\.json|\.yaml)$', schema_view.without_ui(cache_timeout=0), name='schema-json'),
    path('swagger/', schema_view.with_ui('swagger', cache_timeout=0), name='schema-swagger-ui'),
    path('redoc/', schema_view.with_ui('redoc', cache_timeout=0), name='schema-redoc'),
]

