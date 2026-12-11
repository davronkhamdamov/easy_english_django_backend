import uuid
from django.test import TestCase, override_settings
from rest_framework.test import APIRequestFactory
from rest_framework import exceptions, status

from django_app.features.identity.models import User, StudentProfile
from django_app.features.practice.models import PracticeAttempt
from django_app.shared.authentication.gateway import GatewayHeaderAuthentication
from django_app.shared.permissions import IsOwnerOrReadOnly, HasGatewayRole
from django_app.features.identity.views import StudentProfileViewSet


@override_settings(GATEWAY_SECRET='gateway-test-secret')
class GatewayHeaderAuthenticationTest(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.auth = GatewayHeaderAuthentication()
        self.valid_uuid = str(uuid.uuid4())
        self.user_email = "gateway_student@example.com"

    def test_valid_identity_header_resolves_and_lazy_creates_user(self):
        request = self.factory.get('/api/v1/profile/', **{
            'HTTP_X_GATEWAY_SECRET': 'gateway-test-secret',
            'HTTP_X_USER_ID': self.valid_uuid,
            'HTTP_X_USER_EMAIL': self.user_email,
            'HTTP_X_USER_ROLES': 'student,premium',
        })

        result = self.auth.authenticate(request)
        self.assertIsNotNone(result)
        user, auth_data = result

        self.assertEqual(str(user.id), self.valid_uuid)
        self.assertEqual(user.email, self.user_email)
        self.assertTrue(user.is_authenticated)
        self.assertEqual(auth_data['roles'], ['student', 'premium'])
        self.assertTrue(auth_data['gateway_authenticated'])
        self.assertEqual(request.user_roles, ['student', 'premium'])

        # Verify StudentProfile lazy creation
        profile = StudentProfile.objects.filter(user=user).first()
        self.assertIsNotNone(profile)

    def test_missing_identity_header_returns_none(self):
        request = self.factory.get('/api/v1/profile/')
        result = self.auth.authenticate(request)
        self.assertIsNone(result)

    def test_string_user_id_authenticates_successfully(self):
        request = self.factory.get('/api/v1/profile/', **{
            'HTTP_X_GATEWAY_SECRET': 'gateway-test-secret',
            'HTTP_X_USER_ID': 'usr_01883aafb8b2',
            'HTTP_X_USER_EMAIL': 'usr_student@example.com',
            'HTTP_X_USER_ROLES': 'student',
        })
        result = self.auth.authenticate(request)
        self.assertIsNotNone(result)
        user, auth_data = result
        self.assertEqual(user.username, 'usr_01883aafb8b2')
        self.assertEqual(user.gateway_id, 'usr_01883aafb8b2')
        self.assertTrue(user.is_authenticated)
        self.assertEqual(auth_data['gateway_user_id'], 'usr_01883aafb8b2')

    def test_empty_user_id_raises_authentication_failed(self):
        request = self.factory.get('/api/v1/profile/', **{
            'HTTP_X_GATEWAY_SECRET': 'gateway-test-secret',
            'HTTP_X_USER_ID': '   ',
        })
        with self.assertRaises(exceptions.AuthenticationFailed):
            self.auth.authenticate(request)

    def test_singular_user_role_header(self):
        request = self.factory.get('/api/v1/profile/', **{
            'HTTP_X_GATEWAY_SECRET': 'gateway-test-secret',
            'HTTP_X_USER_ID': 'usr_2d102803c1c4',
            'HTTP_X_USER_ROLE': 'instructor',
        })
        _, auth_data = self.auth.authenticate(request)
        self.assertEqual(auth_data['roles'], ['instructor'])
        self.assertEqual(request.user_roles, ['instructor'])

    def test_existing_user_idempotent_resolution(self):
        # Pre-create user
        user_uuid = uuid.uuid4()
        user = User.objects.create(id=user_uuid, email='existing@example.com', username='existing@example.com')

        request = self.factory.get('/api/v1/profile/', **{
            'HTTP_X_GATEWAY_SECRET': 'gateway-test-secret',
            'HTTP_X_USER_ID': str(user_uuid),
            'HTTP_X_USER_EMAIL': 'updated@example.com',
            'HTTP_X_USER_ROLES': 'student',
        })

        result = self.auth.authenticate(request)
        resolved_user, _ = result

        self.assertEqual(resolved_user.id, user_uuid)
        self.assertEqual(resolved_user.email, 'updated@example.com')
        # Ensure duplicate user was NOT created
        self.assertEqual(User.objects.filter(id=user_uuid).count(), 1)

    def test_multiple_roles_parsing(self):
        request = self.factory.get('/api/v1/profile/', **{
            'HTTP_X_GATEWAY_SECRET': 'gateway-test-secret',
            'HTTP_X_USER_ID': self.valid_uuid,
            'HTTP_X_USER_EMAIL': self.user_email,
            'HTTP_X_USER_ROLES': 'student, teacher , admin ',
        })

        _, auth_data = self.auth.authenticate(request)
        self.assertEqual(auth_data['roles'], ['student', 'teacher', 'admin'])

    @override_settings(GATEWAY_SECRET='secret_key_999')
    def test_gateway_secret_verification_rejects_untrusted_header(self):
        # Untrusted request without secret header
        request = self.factory.get('/api/v1/profile/', **{
            'HTTP_X_USER_ID': self.valid_uuid,
            'HTTP_X_USER_EMAIL': self.user_email,
        })
        with self.assertRaises(exceptions.AuthenticationFailed):
            self.auth.authenticate(request)

        # Trusted request with correct secret header
        request_trusted = self.factory.get('/api/v1/profile/', **{
            'HTTP_X_USER_ID': self.valid_uuid,
            'HTTP_X_USER_EMAIL': self.user_email,
            'HTTP_X_GATEWAY_SECRET': 'secret_key_999',
        })
        result = self.auth.authenticate(request_trusted)
        self.assertIsNotNone(result)

    def test_owner_permission_isolation(self):
        user_a = User.objects.create(id=uuid.uuid4(), email='usera@example.com', username='usera')
        user_b = User.objects.create(id=uuid.uuid4(), email='userb@example.com', username='userb')

        attempt_a = PracticeAttempt.objects.create(
            user=user_a,
            module_type='grammar',
            practice_type='exercise',
            score=90.0
        )

        perm = IsOwnerOrReadOnly()

        # User A accessing User A's object
        req_a = self.factory.put('/api/v1/practice/1/')
        req_a.user = user_a
        self.assertTrue(perm.has_object_permission(req_a, None, attempt_a))

        # User B accessing User A's object with PUT
        req_b = self.factory.put('/api/v1/practice/1/')
        req_b.user = user_b
        self.assertFalse(perm.has_object_permission(req_b, None, attempt_a))

    def test_has_gateway_role_permission(self):
        user = User.objects.create(id=uuid.uuid4(), email='roleuser@example.com', username='roleuser')

        req = self.factory.get('/api/v1/admin-only/')
        req.user = user
        req.user_roles = ['student', 'teacher']

        perm = HasGatewayRole(required_role='teacher')
        self.assertTrue(perm.has_permission(req, None))

        perm_admin = HasGatewayRole(required_role='admin')
        self.assertFalse(perm_admin.has_permission(req, None))

    def test_proxy_user_fallback_when_db_create_fails(self):
        from unittest.mock import patch
        request = self.factory.get('/api/v1/profile/', **{
            'HTTP_X_GATEWAY_SECRET': 'gateway-test-secret',
            'HTTP_X_USER_ID': 'usr_mock_fallback_999',
            'HTTP_X_USER_EMAIL': 'fallback@example.com',
        })
        with patch.object(User.objects, 'create', side_effect=Exception("DB write failure")):
            result = self.auth.authenticate(request)
            self.assertIsNotNone(result)
            user, auth_data = result
            self.assertTrue(user.is_authenticated)
            self.assertEqual(user.username, 'usr_mock_fallback_999')
            self.assertEqual(auth_data['gateway_user_id'], 'usr_mock_fallback_999')

    def test_grammar_topics_endpoint_with_string_user_id(self):
        from rest_framework.test import APIClient
        client = APIClient()
        response = client.get('/api/v1/grammar/topics/', HTTP_X_USER_ID='usr_01883aafb8b2', HTTP_X_GATEWAY_SECRET='gateway-test-secret')
        self.assertEqual(response.status_code, status.HTTP_200_OK)


    def test_internal_deletion_requires_secret_and_can_be_retried(self):
        from rest_framework.test import APIClient

        client = APIClient()
        account_id = 'account-deletion-test'
        details = {'HTTP_X_USER_ID': account_id, 'HTTP_X_GATEWAY_SECRET': 'gateway-test-secret'}
        self.assertEqual(client.get('/api/v1/grammar/topics/', **details).status_code, 200)
        user = User.objects.get(username=account_id)
        self.assertTrue(StudentProfile.objects.filter(user=user).exists())
        path = f'/internal/accounts/{account_id}/'
        self.assertEqual(client.delete(path).status_code, 403)
        for _ in range(2):
            self.assertEqual(client.delete(path, HTTP_X_GATEWAY_SECRET='gateway-test-secret').status_code, 204)
        self.assertFalse(User.objects.filter(pk=user.pk).exists())
        self.assertFalse(StudentProfile.objects.filter(user_id=user.pk).exists())
