from rest_framework import permissions
from rest_framework.exceptions import ValidationError

from django_app.shared.graph_views import GraphModelViewSet
from .models import StudentProfile
from .serializers import StudentProfileSerializer


class StudentProfileViewSet(GraphModelViewSet):
    """
    Manages fetching and updating student profile preferences, targets, and goals.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = StudentProfileSerializer
    queryset = StudentProfile.objects.all()
    graph_select_related = ('user',)

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            if self.graph_enabled():
                return []
            return StudentProfile.objects.none()
        if self.graph_enabled():
            return self.get_graph_repository().filter(
                user=self.request.user,
                order_by=self.get_graph_ordering(),
                select_related=self.graph_select_related,
            )
        return StudentProfile.objects.filter(user=self.request.user)


    def perform_create(self, serializer):
        if self.graph_enabled():
            if self.get_graph_repository().exists(user=self.request.user):
                raise ValidationError({'detail': 'A profile already exists for this user.'})
            data = dict(serializer.validated_data)
            data['user'] = self.request.user
            serializer.instance = self.get_graph_repository().create(**data)
            return
        serializer.save(user=self.request.user)
