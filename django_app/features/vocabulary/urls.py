from rest_framework.routers import DefaultRouter
from .views import WordBankViewSet, VocabularyMasteryViewSet, VocabularyKnowledgeGraphViewSet

router = DefaultRouter()
router.register(r'wordbank', WordBankViewSet, basename='wordbank')
router.register(r'vocabulary', VocabularyMasteryViewSet, basename='vocabulary')
router.register(r'vocabulary/graph', VocabularyKnowledgeGraphViewSet, basename='vocabulary-graph')

urlpatterns = router.urls
