from rest_framework.permissions import IsAuthenticated, AllowAny, BasePermission


class IsOwnerOrReadOnly(BasePermission):
    """
    Object-level permission allowing read-only access for non-owners,
    and write access only to the resource owner.
    """
    def has_object_permission(self, request, view, obj):
        if request.method in ('GET', 'HEAD', 'OPTIONS'):
            return True
        return hasattr(obj, 'user') and obj.user == request.user


class IsOwner(BasePermission):
    """
    Strict object-level permission granting access only to the resource owner.
    """
    def has_object_permission(self, request, view, obj):
        return hasattr(obj, 'user') and obj.user == request.user


class HasGatewayRole(BasePermission):
    """
    Permission checking if a specific role is present in request.user_roles (supplied by Go Gateway).
    """
    required_role = None

    def __init__(self, required_role=None):
        if required_role:
            self.required_role = required_role

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        user_roles = getattr(request, 'user_roles', [])
        return self.required_role in user_roles if self.required_role else True


class IsGatewayAdmin(HasGatewayRole):
    required_role = 'admin'


class GatewayAdminOrReadOnly(IsGatewayAdmin):
    def has_permission(self, request, view):
        return request.method in ('GET', 'HEAD', 'OPTIONS') or super().has_permission(request, view)
