from django.urls import path

from .views import AdminFeedbackListView, AdminFeedbackStatusView, FeedbackSubmissionView

urlpatterns = [
    path('', FeedbackSubmissionView.as_view(), name='feedback-submit'),
    path('admin/', AdminFeedbackListView.as_view(), name='admin-feedback-list'),
    path('admin/<uuid:pk>/', AdminFeedbackStatusView.as_view(), name='admin-feedback-status'),
]
