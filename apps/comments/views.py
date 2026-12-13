from collections import defaultdict

from django.db import transaction
from django.db.models import Count
from rest_framework import status, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.audit.models import AuditLog
from apps.audit.services import record_audit
from apps.core.filters import apply_date_range, get_bool_param, get_uuid_param
from apps.workspaces.models import WorkspaceMember
from apps.workspaces.permissions import get_member_role, member_workspace_ids

from .models import Comment
from .serializers import CommentSerializer


class CommentViewSet(viewsets.ModelViewSet):
    """
    GET  /api/comments/?document=<uuid>   threaded: top-level comments with nested replies
    GET  /api/comments/?flat=true&...      flat list with filters
    POST /api/comments/                    {"document": "<uuid>", "content": "...", "parent": null}

    Filters: ?document= ?author= ?parent=<uuid> ?is_resolved= ?search=<icontains>
             ?created_after= ?created_before=
    """

    serializer_class = CommentSerializer

    def get_queryset(self):
        queryset = (
            Comment.objects.filter(document__workspace_id__in=member_workspace_ids(self.request.user))
            .select_related('author', 'document', 'document__workspace', 'parent')
            .annotate(reply_count=Count('replies'))
            .order_by('created_at')
        )
        if self.action != 'list':
            return queryset

        request = self.request
        for param, field in (('document', 'document_id'), ('author', 'author_id'), ('parent', 'parent_id')):
            value = get_uuid_param(request, param)
            if value:
                queryset = queryset.filter(**{field: value})

        is_resolved = get_bool_param(request, 'is_resolved')
        if is_resolved is not None:
            queryset = queryset.filter(is_resolved=is_resolved)

        search = request.query_params.get('search', '').strip()
        if search:
            queryset = queryset.filter(content__icontains=search)

        return apply_date_range(queryset, request, 'created_at', 'created_after', 'created_before')

    def _is_threaded(self):
        params = self.request.query_params
        return 'document' in params and 'parent' not in params and not get_bool_param(self.request, 'flat')

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        if not self._is_threaded():
            return super().list(request, *args, **kwargs)

        children_map = defaultdict(list)
        top_level = []
        for comment in queryset.order_by('created_at'):
            if comment.parent_id is None:
                top_level.append(comment)
            else:
                children_map[comment.parent_id].append(comment)

        context = {**self.get_serializer_context(), 'children_map': children_map}
        page = self.paginate_queryset(top_level)
        if page is not None:
            data = CommentSerializer(page, many=True, context=context).data
            return self.get_paginated_response(data)
        return Response(CommentSerializer(top_level, many=True, context=context).data)

    def _check_can_modify(self, comment, action):
        if comment.author_id == self.request.user.id:
            return
        role = get_member_role(self.request.user, comment.document.workspace_id)
        if role != WorkspaceMember.Role.ADMIN:
            raise PermissionDenied(f'Only the author or a workspace admin can {action} this comment.')

    def perform_create(self, serializer):
        with transaction.atomic():
            comment = serializer.save(author=self.request.user)
            record_audit(
                actor=self.request.user,
                action=AuditLog.Action.CREATED,
                model_name=AuditLog.ModelName.COMMENT,
                object_id=comment.id,
                workspace=comment.document.workspace,
                changes={'document': str(comment.document_id), 'parent': str(comment.parent_id or '')},
            )

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        comment = self.get_queryset().get(pk=serializer.instance.pk)
        return Response(CommentSerializer(comment, context=self.get_serializer_context()).data,
                        status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        self._check_can_modify(serializer.instance, 'edit')
        if 'content' in serializer.validated_data and serializer.instance.author_id != self.request.user.id:
            raise PermissionDenied('Only the author can change the comment text.')
        with transaction.atomic():
            comment = serializer.save()
            record_audit(
                actor=self.request.user,
                action=AuditLog.Action.UPDATED,
                model_name=AuditLog.ModelName.COMMENT,
                object_id=comment.id,
                workspace=comment.document.workspace,
                changes={k: v for k, v in serializer.validated_data.items()},
            )

    def perform_destroy(self, instance):
        self._check_can_modify(instance, 'delete')
        with transaction.atomic():
            record_audit(
                actor=self.request.user,
                action=AuditLog.Action.DELETED,
                model_name=AuditLog.ModelName.COMMENT,
                object_id=instance.id,
                workspace=instance.document.workspace,
                changes={'document': str(instance.document_id)},
            )
            instance.delete()
