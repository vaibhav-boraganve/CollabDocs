from .models import AuditLog


def record_audit(*, actor, action, model_name, object_id, workspace=None, changes=None):
    """Create an AuditLog row. Call this inside the transaction of the action being recorded."""
    return AuditLog.objects.create(
        actor=actor,
        action=action,
        model_name=model_name,
        object_id=object_id,
        workspace=workspace,
        changes=changes or {},
    )
