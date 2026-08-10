from rest_framework.routers import DefaultRouter
from .views import UserLearningMemoryViewSet

router = DefaultRouter()
router.register(r'memory', UserLearningMemoryViewSet, basename='memory')

urlpatterns = router.urls
