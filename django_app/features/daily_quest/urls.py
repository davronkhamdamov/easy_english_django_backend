from rest_framework.routers import DefaultRouter
from .views import DailyQuestViewSet

router = DefaultRouter()
router.register(r'daily-quest', DailyQuestViewSet, basename='daily-quest')
router.register(r'daily_quest', DailyQuestViewSet, basename='daily_quest')

urlpatterns = router.urls
