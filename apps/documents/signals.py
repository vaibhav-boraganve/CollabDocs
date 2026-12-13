from apps.audit.models import AuditLog


def capture_adding_state(sender, instance, **kwargs):
    # Django sets _state.adding = False *before* post_save fires, so snapshot it here.
    instance._was_adding = instance._state.adding


def log_document_save(sender, instance, created, raw=False, **kwargs):
    if raw:
        return

    is_new = getattr(instance, '_was_adding', created)
    if is_new:
        action = AuditLog.Action.CREATED
        actor_id = instance.created_by_id
    else:
        action = AuditLog.Action.UPDATED
        actor_id = instance.last_edited_by_id or instance.created_by_id

    AuditLog.objects.create(
        actor_id=actor_id,
        action=action,
        model_name=AuditLog.ModelName.DOCUMENT,
        object_id=instance.pk,
        workspace_id=instance.workspace_id,
        changes={'title': instance.title, 'status': instance.status},
    )
