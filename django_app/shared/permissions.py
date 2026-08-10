from rest_framework.permissions import IsAuthenticated, AllowAny, BasePermission

class IsOwnerOrReadOnly(BasePermission):
    def has_object_permission(self, request, view, obj):
        if request.method in ('GET', 'HEAD', 'OPTIONS'):
            return True
        return hasattr(obj, 'user') and obj.user == request.user
