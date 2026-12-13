from rest_framework.exceptions import PermissionDenied

from .models import WorkspaceMember

Role = WorkspaceMember.Role

ALL_ROLES = (Role.ADMIN, Role.EDITOR, Role.VIEWER)
WRITE_ROLES = (Role.ADMIN, Role.EDITOR)
ADMIN_ONLY = (Role.ADMIN,)


def member_workspace_ids(user):
    """IDs of active workspaces the user belongs to (lazy queryset, usable as a subquery)."""
    return WorkspaceMember.objects.filter(
        user=user, workspace__is_active=True
    ).values_list('workspace_id', flat=True)


def get_member_role(user, workspace_id):
    return (
        WorkspaceMember.objects.filter(workspace_id=workspace_id, user=user)
        .values_list('role', flat=True)
        .first()
    )


def require_role(user, workspace_id, allowed_roles, action='perform this action'):
    role = get_member_role(user, workspace_id)
    if role is None:
        raise PermissionDenied('You are not a member of this workspace.')
    if role not in allowed_roles:
        allowed = ', '.join(str(r) for r in allowed_roles)
        raise PermissionDenied(
            f'Your role "{role}" cannot {action}. Required role: {allowed}.'
        )
    return role
