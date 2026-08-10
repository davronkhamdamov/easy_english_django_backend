from rest_framework.routers import DefaultRouter
from .views import EventAnalyticsViewSet, DashboardAnalyticsViewSet

router = DefaultRouter()
router.register(r'analytics', EventAnalyticsViewSet, basename='analytics')
router.register(r'dashboard', DashboardAnalyticsViewSet, basename='dashboard')

urlpatterns = router.urls
