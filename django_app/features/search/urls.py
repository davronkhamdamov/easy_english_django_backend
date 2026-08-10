from rest_framework.routers import DefaultRouter
from .views import UnifiedSearchViewSet

router = DefaultRouter()
router.register(r'search', UnifiedSearchViewSet, basename='search')

urlpatterns = router.urls
