from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from apps.users.models import User

PASSWORD = 'Str0ng!Passw0rd'


class APIBase(APITestCase):
    def make_user(self, username):
        return User.objects.create_user(
            username=username, email=f'{username}@example.com', password=PASSWORD
        )

    def auth(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')

    def create_workspace(self, user, name='Engineering', members=None):
        self.auth(user)
        body = {'name': name, 'description': 'Team docs'}
        if members is not None:
            body['members'] = members
        response = self.client.post('/api/workspaces/', body, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def add_member(self, admin, workspace_id, user, role):
        self.auth(admin)
        response = self.client.post(
            f'/api/workspaces/{workspace_id}/members/',
            {'user_id': str(user.id), 'role': role},
            format='json',
        )
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def create_document(self, user, workspace_id, **extra):
        self.auth(user)
        body = {'workspace': workspace_id, 'title': 'API Design', 'content': 'Hello world', **extra}
        response = self.client.post('/api/documents/', body, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        return response.data
