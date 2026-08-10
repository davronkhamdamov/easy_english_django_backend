from rest_framework.routers import DefaultRouter
from .views import PracticeAttemptViewSet, UnifiedProgressViewSet

router = DefaultRouter()
router.register(r'practice', PracticeAttemptViewSet, basename='practice')
router.register(r'practice-attempts', PracticeAttemptViewSet, basename='practice-attempts')
router.register(r'progress', UnifiedProgressViewSet, basename='progress')

urlpatterns = router.urls
