from rest_framework.routers import DefaultRouter
from .views import SpeakingPromptViewSet

router = DefaultRouter()
router.register(r'speaking/prompts', SpeakingPromptViewSet, basename='speaking-prompts')

urlpatterns = router.urls
