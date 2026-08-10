from rest_framework.routers import DefaultRouter
from .views import ReadingLessonViewSet

router = DefaultRouter()
router.register(r'reading', ReadingLessonViewSet, basename='reading')

urlpatterns = router.urls
