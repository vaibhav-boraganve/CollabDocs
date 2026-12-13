from .base import PASSWORD, APIBase


class UserTests(APIBase):
    def test_register_returns_token_and_user(self):
        response = self.client.post('/api/users/', {
            'username': 'alice', 'email': 'Alice@Example.com', 'password': PASSWORD,
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIn('token', response.data)
        self.assertEqual(response.data['user']['email'], 'alice@example.com')

    def test_register_rejects_duplicate_email_case_insensitive(self):
        self.make_user('alice')
        response = self.client.post('/api/users/', {
            'username': 'alice2', 'email': 'ALICE@example.com', 'password': PASSWORD,
        }, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('email', response.data['details'])

    def test_register_rejects_weak_password(self):
        response = self.client.post('/api/users/', {
            'username': 'bob', 'email': 'bob@example.com', 'password': '123',
        }, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('password', response.data['details'])

    def test_login_with_username_or_email(self):
        self.make_user('alice')
        for identifier in ('alice', 'alice@example.com'):
            response = self.client.post(
                '/api/users/login/', {'username': identifier, 'password': PASSWORD}, format='json'
            )
            self.assertEqual(response.status_code, 200, response.data)
            self.assertIn('token', response.data)

    def test_login_bad_credentials(self):
        self.make_user('alice')
        response = self.client.post(
            '/api/users/login/', {'username': 'alice', 'password': 'wrong'}, format='json'
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data['error'], 'Invalid username/email or password.')

    def test_me_requires_auth_and_returns_profile(self):
        self.assertEqual(self.client.get('/api/users/me/').status_code, 401)
        alice = self.make_user('alice')
        self.create_workspace(alice)
        response = self.client.get('/api/users/me/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['workspace_count'], 1)

    def test_search_users(self):
        alice = self.make_user('alice')
        self.make_user('bob')
        self.auth(alice)
        response = self.client.get('/api/users/?search=bo')
        self.assertEqual([u['username'] for u in response.data['results']], ['bob'])
