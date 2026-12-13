from django.db import transaction
from django.db.models import Count, Q
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.audit.models import AuditLog
from apps.audit.services import record_audit
from apps.core.filters import apply_date_range, get_list_param, get_uuid_param
from apps.tags.models import Tag
from apps.workspaces.models import WorkspaceMember
from apps.workspaces.permissions import WRITE_ROLES, get_member_role, member_workspace_ids, require_role

from . import services
from .models import Document
from .serializers import (
    DocumentSerializer,
    DocumentTagsSerializer,
    DocumentVersionSerializer,
    DocumentWriteSerializer,
)

ORDERING_FIELDS = {'title', '-title', 'created_at', '-created_at', 'updated_at', '-updated_at'}


class DocumentViewSet(viewsets.ModelViewSet):
    """
    Documents in active workspaces the user belongs to.

    List filters:
      ?search=<text>          OR across title, content and tag names (Q objects)
      ?workspace=<uuid>
      ?status=draft,published (status__in)
      ?tag=python,django      (any of the tags)
      ?created_by=<uuid>
      ?created_after= / ?created_before=   (created_at__gte / __lte)
      ?updated_after= / ?updated_before=   (updated_at__gte / __lte)
      ?ordering=-updated_at
    """

    serializer_class = DocumentSerializer

    def get_queryset(self):
        queryset = (
            Document.objects.filter(workspace_id__in=member_workspace_ids(self.request.user))
            .select_related('workspace', 'created_by', 'last_edited_by')
            .prefetch_related('tags')
            .annotate(
                version_count=Count('versions', distinct=True),
                comment_count=Count('comments', distinct=True),
            )
            .order_by('-updated_at')
        )
        if self.action != 'list':
            return queryset
        return self._apply_filters(queryset)

    def _apply_filters(self, queryset):
        request = self.request
        params = request.query_params

        search = params.get('search', '').strip()
        if search:
            tagged_ids = Document.tags.through.objects.filter(
                tag__name__icontains=search
            ).values_list('document_id', flat=True)
            queryset = queryset.filter(
                Q(title__icontains=search) | Q(content__icontains=search) | Q(id__in=tagged_ids)
            )

        workspace_id = get_uuid_param(request, 'workspace')
        if workspace_id:
            queryset = queryset.filter(workspace_id=workspace_id)

        statuses = get_list_param(request, 'status', choices=Document.Status.values)
        if statuses:
            queryset = queryset.filter(status__in=statuses)

        tags = [t.lower() for t in get_list_param(request, 'tag')]
        if tags:
            tagged_ids = Document.tags.through.objects.filter(
                tag__name__in=tags
            ).values_list('document_id', flat=True)
            queryset = queryset.filter(id__in=tagged_ids)

        created_by = get_uuid_param(request, 'created_by')
        if created_by:
            queryset = queryset.filter(created_by_id=created_by)

        queryset = apply_date_range(queryset, request, 'created_at', 'created_after', 'created_before')
        queryset = apply_date_range(queryset, request, 'updated_at', 'updated_after', 'updated_before')

        ordering = params.get('ordering')
        if ordering in ORDERING_FIELDS:
            queryset = queryset.order_by(ordering)
        return queryset

    def _fresh(self, document_id):
        return self.get_queryset().get(pk=document_id)

    def create(self, request, *args, **kwargs):
        serializer = DocumentWriteSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        document = services.create_document(user=request.user, **serializer.validated_data)
        return Response(DocumentSerializer(self._fresh(document.id)).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        document = self.get_object()
        require_role(request.user, document.workspace_id, WRITE_ROLES, 'edit documents')

        serializer = DocumentWriteSerializer(
            document, data=request.data, partial=partial, context={'request': request}
        )
        serializer.is_valid(raise_exception=True)
        services.update_document(document_id=document.id, user=request.user, **serializer.validated_data)
        return Response(DocumentSerializer(self._fresh(document.id)).data)

    def destroy(self, request, *args, **kwargs):
        document = self.get_object()
        role = get_member_role(request.user, document.workspace_id)
        if role != WorkspaceMember.Role.ADMIN and document.created_by_id != request.user.id:
            raise PermissionDenied('Only workspace admins or the document creator can delete it.')
        services.delete_document(document=document, actor=request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['get'])
    def versions(self, request, pk=None):
        document = self.get_object()
        versions = document.versions.select_related('edited_by')

        min_version = request.query_params.get('min_version')
        if min_version and min_version.isdigit():
            versions = versions.filter(version_number__gte=int(min_version))

        page = self.paginate_queryset(versions)
        if page is not None:
            return self.get_paginated_response(DocumentVersionSerializer(page, many=True).data)
        return Response(DocumentVersionSerializer(versions, many=True).data)

    @action(detail=True, methods=['get', 'post', 'delete'])
    def tags(self, request, pk=None):
        """GET lists tags; POST {"tags": [...]} adds tags; DELETE {"tags": [...]} removes tags."""
        document = self.get_object()

        if request.method == 'GET':
            return Response({'document': document.id, 'tags': [t.name for t in document.tags.all()]})

        require_role(request.user, document.workspace_id, WRITE_ROLES, 'change document tags')
        serializer = DocumentTagsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        names = serializer.validated_data['tags']

        with transaction.atomic():
            if request.method == 'POST':
                services.attach_tags(document, names, actor=request.user)
                change = {'tags_added': names}
            else:
                document.tags.remove(*Tag.objects.filter(name__in=names))
                change = {'tags_removed': names}
            record_audit(
                actor=request.user,
                action=AuditLog.Action.UPDATED,
                model_name=AuditLog.ModelName.DOCUMENT,
                object_id=document.id,
                workspace=document.workspace,
                changes=change,
            )

        tags = list(document.tags.values_list('name', flat=True))
        response_status = status.HTTP_201_CREATED if request.method == 'POST' else status.HTTP_200_OK
        return Response({'document': document.id, 'tags': sorted(tags)}, status=response_status)

    @action(detail=False, methods=['get'])
    def summary(self, request):
        """Aggregated counts across every document the user can see."""
        queryset = Document.objects.filter(workspace_id__in=member_workspace_ids(request.user))

        totals = queryset.aggregate(
            total=Count('id'),
            draft=Count('id', filter=Q(status=Document.Status.DRAFT)),
            published=Count('id', filter=Q(status=Document.Status.PUBLISHED)),
            archived=Count('id', filter=Q(status=Document.Status.ARCHIVED)),
            created_by_me=Count('id', filter=Q(created_by=request.user)),
        )
        by_workspace = (
            queryset.values('workspace_id', 'workspace__name')
            .annotate(document_count=Count('id'))
            .order_by('-document_count', 'workspace__name')
        )
        most_discussed = (
            queryset.annotate(comment_count=Count('comments'))
            .filter(comment_count__gt=0)
            .order_by('-comment_count')
            .values('id', 'title', 'comment_count')[:5]
        )
        return Response({
            'totals': totals,
            'by_workspace': [
                {'workspace_id': row['workspace_id'], 'workspace_name': row['workspace__name'],
                 'document_count': row['document_count']}
                for row in by_workspace
            ],
            'most_discussed': list(most_discussed),
        })
