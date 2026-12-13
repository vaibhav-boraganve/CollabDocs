from datetime import timedelta

from django.db.models import Count, OuterRef, Prefetch, Q, Subquery
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.audit.models import AuditLog
from apps.comments.models import Comment
from apps.core.filters import apply_date_range, get_list_param
from apps.documents.models import Document, DocumentVersion
from apps.tags.models import Tag
from apps.users.models import User

from . import services
from .models import Workspace, WorkspaceMember
from .permissions import ADMIN_ONLY, ALL_ROLES, require_role
from .serializers import (
    AddMemberSerializer,
    WorkspaceDetailSerializer,
    WorkspaceMemberSerializer,
    WorkspaceSerializer,
)

Role = WorkspaceMember.Role


class WorkspaceViewSet(viewsets.ModelViewSet):
    """
    Only workspaces the requesting user is a member of are visible.

    List filters: ?name=<icontains>  ?is_active=true|false|all (default true)
                  ?role=admin,editor  ?created_after=  ?created_before=
    """

    def get_serializer_class(self):
        if self.action in ('retrieve', 'create'):
            return WorkspaceDetailSerializer
        return WorkspaceSerializer

    def get_queryset(self):
        user = self.request.user
        my_role = WorkspaceMember.objects.filter(workspace=OuterRef('pk'), user=user).values('role')[:1]
        my_workspace_ids = WorkspaceMember.objects.filter(user=user).values_list('workspace_id', flat=True)

        queryset = (
            Workspace.objects.filter(id__in=my_workspace_ids)
            .select_related('owner')
            .annotate(
                member_count=Count('memberships', distinct=True),
                document_count=Count('documents', distinct=True),
                current_user_role=Subquery(my_role),
            )
            .order_by('-created_at')
        )

        if self.action == 'retrieve':
            queryset = queryset.prefetch_related(
                Prefetch('memberships', queryset=WorkspaceMember.objects.select_related('user'))
            )

        if self.action != 'list':
            return queryset.filter(is_active=True)

        params = self.request.query_params
        is_active = params.get('is_active', 'true').lower()
        if is_active in ('true', 'false'):
            queryset = queryset.filter(is_active=(is_active == 'true'))
        elif is_active != 'all':
            raise ValidationError({'is_active': 'Use true, false or all.'})

        name = params.get('name', '').strip()
        if name:
            queryset = queryset.filter(name__icontains=name)

        roles = get_list_param(self.request, 'role', choices=Role.values)
        if roles:
            queryset = queryset.filter(
                id__in=WorkspaceMember.objects.filter(user=user, role__in=roles).values_list(
                    'workspace_id', flat=True
                )
            )

        return apply_date_range(queryset, self.request, 'created_at', 'created_after', 'created_before')

    def _fresh(self, workspace_id):
        return self.get_queryset().prefetch_related(
            Prefetch('memberships', queryset=WorkspaceMember.objects.select_related('user'))
        ).get(pk=workspace_id)

    def create(self, request, *args, **kwargs):
        serializer = WorkspaceSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        workspace = services.create_workspace(
            owner=request.user,
            name=data['name'],
            description=data.get('description', ''),
            members=data.get('members', []),
        )
        output = WorkspaceDetailSerializer(self._fresh(workspace.id), context={'request': request})
        return Response(output.data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        workspace = self.get_object()
        require_role(request.user, workspace.id, ADMIN_ONLY, 'update this workspace')
        serializer = WorkspaceSerializer(
            workspace, data=request.data, partial=partial, context={'request': request}
        )
        serializer.is_valid(raise_exception=True)
        fields = {k: v for k, v in serializer.validated_data.items() if k in ('name', 'description')}
        services.update_workspace(workspace=workspace, actor=request.user, **fields)
        return Response(WorkspaceSerializer(self._fresh(workspace.id), context={'request': request}).data)

    def destroy(self, request, *args, **kwargs):
        workspace = self.get_object()
        require_role(request.user, workspace.id, ADMIN_ONLY, 'delete this workspace')
        services.deactivate_workspace(workspace=workspace, actor=request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['get', 'post'])
    def members(self, request, pk=None):
        workspace = self.get_object()

        if request.method == 'GET':
            memberships = workspace.memberships.select_related('user')
            roles = get_list_param(request, 'role', choices=Role.values)
            if roles:
                memberships = memberships.filter(role__in=roles)
            return Response(WorkspaceMemberSerializer(memberships, many=True).data)

        require_role(request.user, workspace.id, ADMIN_ONLY, 'add members')
        serializer = AddMemberSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        membership = services.add_member(workspace=workspace, actor=request.user, **serializer.validated_data)
        membership = WorkspaceMember.objects.select_related('user').get(pk=membership.pk)
        return Response(WorkspaceMemberSerializer(membership).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'])
    def stats(self, request, pk=None):
        workspace = self.get_object()
        require_role(request.user, workspace.id, ALL_ROLES, 'view stats')

        members = workspace.memberships.aggregate(
            total=Count('id'),
            admins=Count('id', filter=Q(role=Role.ADMIN)),
            editors=Count('id', filter=Q(role=Role.EDITOR)),
            viewers=Count('id', filter=Q(role=Role.VIEWER)),
        )
        documents = Document.objects.filter(workspace=workspace).aggregate(
            total=Count('id'),
            draft=Count('id', filter=Q(status=Document.Status.DRAFT)),
            published=Count('id', filter=Q(status=Document.Status.PUBLISHED)),
            archived=Count('id', filter=Q(status=Document.Status.ARCHIVED)),
        )
        comments = Comment.objects.filter(document__workspace=workspace).aggregate(
            total=Count('id'),
            top_level=Count('id', filter=Q(parent__isnull=True)),
            replies=Count('id', filter=Q(parent__isnull=False)),
            resolved=Count('id', filter=Q(is_resolved=True)),
        )
        versions = DocumentVersion.objects.filter(document__workspace=workspace).aggregate(
            total=Count('id')
        )
        top_contributors = (
            User.objects.filter(document_versions__document__workspace=workspace)
            .annotate(edit_count=Count('document_versions'))
            .order_by('-edit_count', 'username')
            .values('id', 'username', 'edit_count')[:5]
        )
        top_tags = (
            Tag.objects.filter(documents__workspace=workspace)
            .annotate(document_count=Count('documents'))
            .order_by('-document_count', 'name')
            .values('name', 'document_count')[:5]
        )
        activity_last_7_days = AuditLog.objects.filter(
            workspace=workspace, timestamp__gte=timezone.now() - timedelta(days=7)
        ).count()

        return Response({
            'workspace': {'id': workspace.id, 'name': workspace.name},
            'members': members,
            'documents': documents,
            'comments': comments,
            'total_versions': versions['total'],
            'top_contributors': list(top_contributors),
            'top_tags': list(top_tags),
            'activity_last_7_days': activity_last_7_days,
        })
