from rest_framework.routers import DefaultRouter
from .views import AchievementMotivationViewSet

router = DefaultRouter()
router.register(r'motivation', AchievementMotivationViewSet, basename='motivation')

urlpatterns = router.urls
