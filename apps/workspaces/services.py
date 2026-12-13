import logging

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from rest_framework.exceptions import NotFound

from apps.audit.models import AuditLog
from apps.audit.services import record_audit
from apps.core.exceptions import ConflictError

from .models import Workspace, WorkspaceMember

logger = logging.getLogger(__name__)
User = get_user_model()


def _add_member(workspace, user, role, actor):
    membership = WorkspaceMember.objects.create(workspace=workspace, user=user, role=role)
    record_audit(
        actor=actor,
        action=AuditLog.Action.CREATED,
        model_name=AuditLog.ModelName.WORKSPACE_MEMBER,
        object_id=membership.id,
        workspace=workspace,
        changes={'user': user.username, 'role': role},
    )
    return membership


def create_workspace(*, owner, name, description='', members=None):
    """
    Creates the workspace, the owner's admin membership, any initial members and
    their audit logs in ONE transaction. If any member email is unknown or
    duplicated, everything (including the workspace row) is rolled back.
    """
    members = members or []
    current_email = None
    try:
        with transaction.atomic():
            workspace = Workspace.objects.create(owner=owner, name=name, description=description)
            record_audit(
                actor=owner,
                action=AuditLog.Action.CREATED,
                model_name=AuditLog.ModelName.WORKSPACE,
                object_id=workspace.id,
                workspace=workspace,
                changes={'name': name},
            )
            _add_member(workspace, owner, WorkspaceMember.Role.ADMIN, actor=owner)

            for entry in members:
                current_email = entry['email']
                user = User.objects.get(email__iexact=current_email, is_active=True)
                _add_member(workspace, user, entry['role'], actor=owner)
    except User.DoesNotExist:
        logger.warning(
            'Transaction rolled back: workspace "%s" not created, unknown member email %s',
            name, current_email,
        )
        raise NotFound(
            f'Workspace was not created (transaction rolled back): '
            f'no active user with email "{current_email}".'
        )
    except IntegrityError:
        logger.warning(
            'Transaction rolled back: workspace "%s" not created, duplicate member %s',
            name, current_email,
        )
        raise ConflictError(
            f'Workspace was not created (transaction rolled back): '
            f'"{current_email}" is listed more than once or is the owner.'
        )

    logger.info('Workspace "%s" created with %d member(s)', name, len(members) + 1)
    return workspace


def add_member(*, workspace, actor, role, user_id=None, email=None):
    try:
        if user_id:
            user = User.objects.get(pk=user_id, is_active=True)
        else:
            user = User.objects.get(email__iexact=email, is_active=True)
    except User.DoesNotExist:
        raise NotFound(f'No active user found with {"id" if user_id else "email"} "{user_id or email}".')

    try:
        with transaction.atomic():
            return _add_member(workspace, user, role, actor=actor)
    except IntegrityError:
        raise ConflictError(f'User "{user.username}" is already a member of this workspace.')


def update_workspace(*, workspace, actor, **fields):
    with transaction.atomic():
        changes = {}
        for key, value in fields.items():
            if getattr(workspace, key) != value:
                changes[key] = {'from': getattr(workspace, key), 'to': value}
                setattr(workspace, key, value)
        workspace.save()
        record_audit(
            actor=actor,
            action=AuditLog.Action.UPDATED,
            model_name=AuditLog.ModelName.WORKSPACE,
            object_id=workspace.id,
            workspace=workspace,
            changes=changes,
        )
    return workspace


def deactivate_workspace(*, workspace, actor):
    with transaction.atomic():
        workspace.is_active = False
        workspace.save(update_fields=['is_active', 'updated_at'])
        record_audit(
            actor=actor,
            action=AuditLog.Action.DELETED,
            model_name=AuditLog.ModelName.WORKSPACE,
            object_id=workspace.id,
            workspace=workspace,
            changes={'is_active': False},
        )
