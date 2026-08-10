from rest_framework.routers import DefaultRouter
from .views import WritingPromptViewSet

router = DefaultRouter()
router.register(r'writing/prompts', WritingPromptViewSet, basename='writing-prompts')

urlpatterns = router.urls
