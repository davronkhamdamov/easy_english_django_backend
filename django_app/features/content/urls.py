from rest_framework.routers import DefaultRouter
from .views import ContentEngineViewSet

router = DefaultRouter()
router.register(r'content', ContentEngineViewSet, basename='content')

urlpatterns = router.urls
