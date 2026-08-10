from rest_framework.routers import DefaultRouter
from .views import PodcastLessonViewSet

router = DefaultRouter()
router.register(r'podcast', PodcastLessonViewSet, basename='podcast')

urlpatterns = router.urls
