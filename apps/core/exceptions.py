from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler


class ConflictError(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = 'The request conflicts with the current state of the resource.'
    default_code = 'conflict'


def error_response(message, status_code, details=None):
    body = {'error': message, 'status_code': status_code}
    if details:
        body['details'] = details
    return Response(body, status=status_code)


def custom_exception_handler(exc, context):
    """
    Wraps every error in a consistent shape:
        {"error": "<message>", "status_code": <int>, "details": {...optional}}
    """
    if isinstance(exc, ObjectDoesNotExist):
        return error_response(str(exc) or 'Resource not found.', status.HTTP_404_NOT_FOUND)

    if isinstance(exc, IntegrityError):
        return error_response(
            'Database integrity error: the resource already exists or violates a constraint.',
            status.HTTP_409_CONFLICT,
        )

    response = exception_handler(exc, context)
    if response is None:
        return None

    data = response.data
    if isinstance(exc, ValidationError):
        message = 'Validation failed.'
        if isinstance(data, list):
            message, details = ' '.join(str(item) for item in data), None
        elif isinstance(data, dict) and set(data) == {'non_field_errors'}:
            message, details = ' '.join(str(e) for e in data['non_field_errors']), None
        else:
            details = data
        return error_response(message, response.status_code, details)

    if isinstance(data, dict) and 'detail' in data:
        return error_response(str(data['detail']), response.status_code)

    return error_response('Request failed.', response.status_code, data)
