from rest_framework.routers import DefaultRouter
from .views import (
    PlacementDiagnosticViewSet, TestResultViewSet,
    MockExamViewSet, MockExamResultViewSet, AssessmentEngineViewSet
)

router = DefaultRouter()
router.register(r'placement', PlacementDiagnosticViewSet, basename='placement')
router.register(r'test-results', TestResultViewSet, basename='test-results')
router.register(r'mock-exam', MockExamViewSet, basename='mock-exam')
router.register(r'mock-results', MockExamResultViewSet, basename='mock-results')
router.register(r'assessment', AssessmentEngineViewSet, basename='assessment')

urlpatterns = router.urls
