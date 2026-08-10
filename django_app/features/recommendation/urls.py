from rest_framework.routers import DefaultRouter
from .views import RecommendationEngineViewSet, ContentRecommendationViewSet

router = DefaultRouter()
router.register(r'recommendations', RecommendationEngineViewSet, basename='recommendations')
router.register(r'content-recommendations', ContentRecommendationViewSet, basename='content-recommendations')

urlpatterns = router.urls
