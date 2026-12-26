import uuid
from django.utils.crypto import constant_time_compare
import logging
from django.conf import settings
from django.contrib.auth import get_user_model
from rest_framework import authentication, exceptions

from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository

logger = logging.getLogger(__name__)
User = get_user_model()


class GatewayHeaderAuthentication(authentication.BaseAuthentication):
    """
    Lightweight DRF authentication backend consuming identity verified and forwarded
    by the Go API Gateway via trusted HTTP headers:
      - X-User-ID (required UUID or string ID like 'usr_01883aafb8b2')
      - X-User-Email (optional email string)
      - X-User-Role / X-User-Roles (optional role or comma-separated role list)
      - X-Gateway-Secret (required when forwarding an identity)
    """

    def authenticate(self, request):
        raw_user_id = request.META.get('HTTP_X_USER_ID')

        # If no gateway identity header is present, return None to allow unauthenticated/anonymous or fallback
        if raw_user_id is None:
            return None

        user_id_str = str(raw_user_id).strip()
        if not user_id_str or len(user_id_str) > 255 or any(c in user_id_str for c in ('\x00', '\n', '\r')):
            raise exceptions.AuthenticationFailed("Invalid user ID format in gateway header.")

        # 1. Verify the gateway connection before resolving the identity.
        gateway_secret = getattr(settings, 'GATEWAY_SECRET', None)
        incoming_secret = request.META.get('HTTP_X_GATEWAY_SECRET', '')
        if not gateway_secret or not constant_time_compare(incoming_secret, gateway_secret):
            raise exceptions.AuthenticationFailed("Untrusted gateway request.")

        # 2. Resolve User ID: accept standard UUID or string IDs (e.g. usr_<hex>)
        is_uuid = False
        user_uuid = None
        try:
            user_uuid = uuid.UUID(user_id_str)
            is_uuid = True
        except (ValueError, TypeError, AttributeError):
            is_uuid = False
            # Generate deterministic UUID for database compatibility with UUIDField primary key
            user_uuid = uuid.uuid5(uuid.NAMESPACE_DNS, user_id_str)

        # 3. Parse optional email & roles (supports X-User-Roles and X-User-Role)
        email = request.META.get('HTTP_X_USER_EMAIL', '').strip()
        roles_str = (
            request.META.get('HTTP_X_USER_ROLES')
            or request.META.get('HTTP_X_USER_ROLE')
            or ''
        ).strip()
        roles = [r.strip().lower() for r in roles_str.split(',') if r.strip()] if roles_str else []

        if graph_backend_enabled():
            return self._authenticate_graph(
                request, user_id_str, user_uuid, is_uuid, email, roles
            )

        # 4. Resolve or Lazily Synchronize Django User
        user = None
        if is_uuid:
            user = User.objects.filter(id=user_uuid).first()

        if not user:
            user = User.objects.filter(username=user_id_str).first()

        if not user and not is_uuid:
            user = User.objects.filter(id=user_uuid).first()

        if not user and email:
            user = User.objects.filter(email__iexact=email).first()

        if not user:
            # Map string IDs to username; for standard UUIDs derive user_<prefix> or email
            if is_uuid:
                username = email if email else f"user_{str(user_uuid)[:8]}"
            else:
                username = user_id_str

            # Ensure username uniqueness in Django
            if User.objects.filter(username=username).exists():
                username = f"{username}_{str(user_uuid)[:4]}"

            # Ensure unique email to satisfy model unique constraint
            user_email = email if email else f"{username}@gateway.local"
            if User.objects.filter(email__iexact=user_email).exists():
                user_email = f"{username}_{str(user_uuid)[:4]}@gateway.local"

            try:
                user = User.objects.create(
                    id=user_uuid,
                    email=user_email,
                    username=username
                )
                logger.info(f"Created lazy Django User from Go gateway identity: {user.id} ({user.username})")
            except Exception as e:
                logger.warning(f"Could not persist user {user_id_str} to database ({e}). Creating lightweight proxy User object.")
                user = User(
                    id=user_uuid,
                    email=user_email,
                    username=username,
                    is_active=True
                )
        else:
            # Update email if changed upstream and model is persisted
            if email and user.email != email and getattr(user, 'pk', None):
                try:
                    user.email = email
                    user.save(update_fields=['email'])
                except Exception as e:
                    logger.warning(f"Could not update user email: {e}")

        # Ensure StudentProfile exists for persisted user
        if getattr(user, 'pk', None) and getattr(user, '_state', None) and not user._state.adding:
            try:
                from django_app.features.identity.models import StudentProfile
                StudentProfile.objects.get_or_create(user=user)
            except Exception as e:
                logger.warning(f"Could not ensure StudentProfile for user {user.id}: {e}")

        # 5. Attach Gateway metadata to request and user
        user.gateway_id = user_id_str
        user.user_roles = roles
        user.roles = roles

        request.user_roles = roles
        request.gateway_authenticated = True

        auth_data = {
            'roles': roles,
            'gateway_authenticated': True,
            'gateway_user_id': user_id_str,
        }

        return (user, auth_data)

    def _authenticate_graph(self, request, user_id_str, user_uuid, is_uuid, email, roles):
        """Resolve/lazily create the identity in Neo4j instead of SQL."""
        from django_app.features.identity.models import StudentProfile

        repository = GraphRepository(User)
        user = None
        if is_uuid:
            user = repository.first(id=user_uuid)
        if not user:
            user = repository.first(username=user_id_str)
        if not user and not is_uuid:
            user = repository.first(id=user_uuid)
        if not user and email:
            user = repository.first(email__iexact=email)

        if not user:
            if is_uuid:
                username = email if email else f"user_{str(user_uuid)[:8]}"
            else:
                username = user_id_str
            if repository.exists(username=username):
                username = f"{username}_{str(user_uuid)[:4]}"

            user_email = email if email else f"{username}@gateway.local"
            if repository.exists(email__iexact=user_email):
                user_email = f"{username}_{str(user_uuid)[:4]}@gateway.local"
            try:
                user = repository.create(
                    id=user_uuid,
                    email=user_email,
                    username=username,
                    password='',
                    first_name='',
                    last_name='',
                )
                logger.info("Created graph User from Go gateway identity: %s (%s)", user.id, user.username)
            except Exception as exc:
                logger.warning("Could not persist graph user %s (%s). Creating proxy User object.", user_id_str, exc)
                user = User(id=user_uuid, email=user_email, username=username, is_active=True)
        elif email and user.email != email:
            try:
                repository.update(user, email=email)
            except Exception as exc:
                logger.warning("Could not update graph user email: %s", exc)

        if getattr(user, '_state', None) and not user._state.adding:
            try:
                profile_repository = GraphRepository(StudentProfile)
                if not profile_repository.exists(user=user):
                    profile_repository.create(user=user)
            except Exception as exc:
                logger.warning("Could not ensure graph StudentProfile for user %s: %s", user.id, exc)

        user.gateway_id = user_id_str
        user.user_roles = roles
        user.roles = roles
        request.user_roles = roles
        request.gateway_authenticated = True
        auth_data = {
            'roles': roles,
            'gateway_authenticated': True,
            'gateway_user_id': user_id_str,
        }
        return (user, auth_data)

    def authenticate_header(self, request):
        """
        Returns a WWW-Authenticate header string so DRF returns HTTP 401 Unauthorized
        instead of HTTP 403 Forbidden when authentication credentials are missing.
        """
        return 'Bearer realm="api"'
