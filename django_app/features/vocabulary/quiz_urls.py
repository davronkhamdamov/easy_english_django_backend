from django.urls import path
from rest_framework.permissions import IsAuthenticated

from .quiz import (
    AdminVocabularyTestCategoryViewSet, AdminVocabularyTestWordViewSet, VocabularyTestViewSet,
)

urlpatterns = [
    path('tests/', VocabularyTestViewSet.as_view({'get': 'list'}), name='vocabulary-test-list'),
    path('tests/<uuid:pk>/', VocabularyTestViewSet.as_view({'get': 'retrieve'}), name='vocabulary-test-detail'),
    path('tests/<uuid:pk>/submit/', VocabularyTestViewSet.as_view(
        {'post': 'submit'}, permission_classes=[IsAuthenticated],
    ), name='vocabulary-test-submit'),
    path('admin/test-categories/', AdminVocabularyTestCategoryViewSet.as_view({
        'get': 'list', 'post': 'create',
    }), name='admin-vocabulary-test-list'),
    path('admin/test-categories/<uuid:pk>/', AdminVocabularyTestCategoryViewSet.as_view({
        'get': 'retrieve', 'patch': 'partial_update', 'delete': 'destroy',
    }), name='admin-vocabulary-test-detail'),
    path('admin/test-categories/<uuid:category_id>/words/', AdminVocabularyTestWordViewSet.as_view({
        'post': 'create',
    }), name='admin-vocabulary-test-word-list'),
    path('admin/test-categories/<uuid:category_id>/words/<uuid:pk>/', AdminVocabularyTestWordViewSet.as_view({
        'patch': 'partial_update', 'delete': 'destroy',
    }), name='admin-vocabulary-test-word-detail'),
]
