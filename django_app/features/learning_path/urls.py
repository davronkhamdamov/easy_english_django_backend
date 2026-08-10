from rest_framework.routers import DefaultRouter
from .views import LearningPathViewSet

router = DefaultRouter()
router.register(r'learning_path', LearningPathViewSet, basename='learning_path')
router.register(r'learning-path', LearningPathViewSet, basename='learning-path-dash')

urlpatterns = router.urls
