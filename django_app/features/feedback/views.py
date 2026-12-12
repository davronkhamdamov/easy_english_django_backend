import uuid

from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from django_app.shared.authentication.gateway import GatewayHeaderAuthentication
from django_app.shared.pagination import StandardResultsSetPagination
from django_app.shared.permissions import IsGatewayAdmin

from .models import FeedbackSubmission
from .serializers import AdminFeedbackSerializer, FeedbackStatusSerializer, FeedbackSubmissionSerializer


class FeedbackSubmissionView(generics.GenericAPIView):
    authentication_classes = [GatewayHeaderAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser]
    serializer_class = FeedbackSubmissionSerializer

    def post(self, request):
        key = request.headers.get('Idempotency-Key')
        try:
            request_id = uuid.uuid4() if key is None else uuid.UUID(key)
        except ValueError:
            raise ValidationError({'Idempotency-Key': 'Must be a UUID.'})

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fields = serializer.validated_data
        submission, created = FeedbackSubmission.objects.get_or_create(
            user=request.user,
            request_id=request_id,
            defaults={**fields, 'gateway_user_id': request.auth['gateway_user_id']},
        )
        if not created and any(getattr(submission, field) != value for field, value in fields.items()):
            return Response(
                {'detail': 'This submission key was already used for different feedback.'},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(
            self.get_serializer(submission).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class AdminFeedbackListView(generics.ListAPIView):
    authentication_classes = [GatewayHeaderAuthentication]
    permission_classes = [IsGatewayAdmin]
    pagination_class = StandardResultsSetPagination
    serializer_class = AdminFeedbackSerializer

    def get_queryset(self):
        queryset = FeedbackSubmission.objects.all()
        for field in ('category', 'status'):
            value = self.request.query_params.get(field)
            if value:
                queryset = queryset.filter(**{field: value})
        return queryset


class AdminFeedbackStatusView(generics.GenericAPIView):
    authentication_classes = [GatewayHeaderAuthentication]
    permission_classes = [IsGatewayAdmin]
    parser_classes = [JSONParser]
    serializer_class = FeedbackStatusSerializer
    queryset = FeedbackSubmission.objects.all()

    def patch(self, request, pk):
        submission = self.get_object()
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_status = serializer.validated_data['status']
        if new_status != submission.status:
            submission.status = new_status
            submission.save(update_fields=('status', 'updated_at'))
        return Response(AdminFeedbackSerializer(submission).data)
