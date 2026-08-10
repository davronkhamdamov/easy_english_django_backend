from rest_framework.routers import DefaultRouter
from .views import CurriculumTopicNodeViewSet

router = DefaultRouter()
router.register(r'curriculum/nodes', CurriculumTopicNodeViewSet, basename='curriculum-nodes')

urlpatterns = router.urls
