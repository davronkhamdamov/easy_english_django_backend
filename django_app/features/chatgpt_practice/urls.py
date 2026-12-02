from django.urls import path
from .views import ReportImportView, SessionCreateView, SessionDetailView

urlpatterns = [
    path('sessions/', SessionCreateView.as_view(), name='chatgpt-session-create'),
    path('sessions/<uuid:session_id>/', SessionDetailView.as_view(), name='chatgpt-session-detail'),
    path('sessions/<uuid:session_id>/report/', ReportImportView.as_view(), name='chatgpt-report-import'),
]
