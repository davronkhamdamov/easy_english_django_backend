from django.urls import path
from . import oauth
from .views import (
    GrammarHistoryView, ReportImportView, SentenceSessionCreateView,
    SessionCreateView, SessionDetailView, VocabularyHistoryView,
)

urlpatterns = [
    path('oauth/authorize/', oauth.authorize),
    path('oauth/token/', oauth.token),
    path('oauth/jwks/', oauth.jwks),
    path('oauth/approve/', oauth.ApproveView.as_view()),
    path('oauth/status/', oauth.ConnectionStatusView.as_view()),
    path('sessions/', SessionCreateView.as_view(), name='chatgpt-session-create'),
    path('sentence-builder/sessions/', SentenceSessionCreateView.as_view(), name='chatgpt-sentence-session-create'),
    path('grammar/<str:grammar_id>/history/', GrammarHistoryView.as_view(), name='chatgpt-grammar-history'),
    path('vocabulary/<uuid:word_id>/history/', VocabularyHistoryView.as_view(), name='chatgpt-vocabulary-history'),
    path('sessions/<uuid:session_id>/', SessionDetailView.as_view(), name='chatgpt-session-detail'),
    path('sessions/<uuid:session_id>/report/', ReportImportView.as_view(), name='chatgpt-report-import'),
]
