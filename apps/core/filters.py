"""Helpers for reading and validating list-endpoint query parameters."""

import uuid

from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework.exceptions import ValidationError


def get_uuid_param(request, name):
    raw = request.query_params.get(name)
    if raw in (None, ''):
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:
        raise ValidationError({name: f'"{raw}" is not a valid UUID.'})


def get_bool_param(request, name):
    raw = request.query_params.get(name)
    if raw in (None, ''):
        return None
    value = raw.strip().lower()
    if value in ('true', '1', 'yes'):
        return True
    if value in ('false', '0', 'no'):
        return False
    raise ValidationError({name: f'"{raw}" is not a valid boolean. Use true or false.'})


def get_int_param(request, name, minimum=None):
    raw = request.query_params.get(name)
    if raw in (None, ''):
        return None
    try:
        value = int(raw)
    except ValueError:
        raise ValidationError({name: f'"{raw}" is not a valid integer.'})
    if minimum is not None and value < minimum:
        raise ValidationError({name: f'Must be greater than or equal to {minimum}.'})
    return value


def get_list_param(request, name, choices=None):
    """Comma-separated values, e.g. ?status=draft,published"""
    raw = request.query_params.get(name)
    if raw in (None, ''):
        return []
    values = [item.strip() for item in raw.split(',') if item.strip()]
    if choices is not None:
        invalid = [v for v in values if v not in choices]
        if invalid:
            raise ValidationError(
                {name: f'Invalid value(s): {", ".join(invalid)}. Allowed: {", ".join(choices)}.'}
            )
    return values


def apply_date_range(queryset, request, field, gte_param, lte_param):
    """
    Filters `field` with __gte / __lte from two query params. Accepts ISO dates
    (2026-12-01, compared against the date part) or ISO datetimes.
    """
    for param, lookup in ((gte_param, 'gte'), (lte_param, 'lte')):
        raw = request.query_params.get(param)
        if raw in (None, ''):
            continue
        try:
            d = parse_date(raw)
            dt = None if d else parse_datetime(raw)
        except ValueError:
            d = dt = None
        if d is not None:
            queryset = queryset.filter(**{f'{field}__date__{lookup}': d})
        elif dt is not None:
            if timezone.is_naive(dt):
                dt = timezone.make_aware(dt)
            queryset = queryset.filter(**{f'{field}__{lookup}': dt})
        else:
            raise ValidationError({param: f'"{raw}" is not a valid ISO date or datetime.'})
    return queryset
