from rest_framework.routers import DefaultRouter
from .views import SentenceBuilderViewSet

router = DefaultRouter()
router.register(r'sentence-builder', SentenceBuilderViewSet, basename='sentence-builder')

urlpatterns = router.urls
