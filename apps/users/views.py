from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from rest_framework import permissions, status, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.core.filters import apply_date_range

from .serializers import LoginSerializer, RegisterSerializer, UserSerializer

User = get_user_model()


class UserViewSet(viewsets.ModelViewSet):
    """
    POST   /api/users/          register (public)
    POST   /api/users/login/    obtain auth token (public)
    GET    /api/users/me/       current user's profile
    PATCH  /api/users/me/       update own profile
    GET    /api/users/          list/search users (to find people to invite)
    GET    /api/users/{id}/     user detail
    """

    serializer_class = UserSerializer
    http_method_names = ['get', 'post', 'patch', 'delete', 'head', 'options']

    def get_permissions(self):
        if self.action in ('create', 'login'):
            return [permissions.AllowAny()]
        return [permissions.IsAuthenticated()]

    def get_serializer_class(self):
        if self.action == 'create':
            return RegisterSerializer
        if self.action == 'login':
            return LoginSerializer
        return UserSerializer

    def get_queryset(self):
        queryset = User.objects.filter(is_active=True).annotate(
            workspace_count=Count(
                'memberships', filter=Q(memberships__workspace__is_active=True)
            )
        ).order_by('username')
        if self.action != 'list':
            return queryset

        params = self.request.query_params
        search = params.get('search', '').strip()
        if search:
            queryset = queryset.filter(
                Q(username__icontains=search)
                | Q(email__icontains=search)
                | Q(first_name__icontains=search)
                | Q(last_name__icontains=search)
            )
        return apply_date_range(queryset, self.request, 'date_joined', 'joined_after', 'joined_before')

    def create(self, request, *args, **kwargs):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        token, _ = Token.objects.get_or_create(user=user)
        return Response(
            {'user': UserSerializer(user).data, 'token': token.key},
            status=status.HTTP_201_CREATED,
        )

    @action(detail=False, methods=['post'])
    def login(self, request):
        serializer = LoginSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data['user']
        token, _ = Token.objects.get_or_create(user=user)
        return Response({'user': UserSerializer(user).data, 'token': token.key})

    @action(detail=False, methods=['get', 'patch'])
    def me(self, request):
        user = self.get_queryset().get(pk=request.user.pk)
        if request.method == 'PATCH':
            serializer = UserSerializer(user, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            serializer.save()
        return Response(UserSerializer(user).data)

    def partial_update(self, request, *args, **kwargs):
        if str(kwargs.get('pk')) != str(request.user.pk):
            raise PermissionDenied('You can only update your own profile.')
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        user = self.get_object()
        if user.pk != request.user.pk:
            raise PermissionDenied('You can only deactivate your own account.')
        user.is_active = False
        user.save(update_fields=['is_active'])
        Token.objects.filter(user=user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
