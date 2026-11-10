from rest_framework.routers import DefaultRouter
from .views import (
    GrammarTopicViewSet, GrammarExerciseViewSet,
    GrammarMistakeViewSet, GrammarEvaluationViewSet
)

router = DefaultRouter()
router.register(r'grammar/topics', GrammarTopicViewSet, basename='grammar-topics')
router.register(r'grammar/exercise', GrammarExerciseViewSet, basename='grammar-exercise')
router.register(r'grammar/mistakes', GrammarMistakeViewSet, basename='grammar-mistakes')
router.register(r'grammar/evaluate', GrammarEvaluationViewSet, basename='grammar-evaluate')

urlpatterns = router.urls
