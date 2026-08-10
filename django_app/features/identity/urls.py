from rest_framework.routers import DefaultRouter
from .views import StudentProfileViewSet

router = DefaultRouter()
router.register(r'profile', StudentProfileViewSet, basename='profile')

urlpatterns = router.urls
