from django.test import TestCase, Client

class SwaggerApiDocumentationTests(TestCase):
    def setUp(self):
        self.client = Client()

    def test_swagger_ui_endpoint(self):
        response = self.client.get('/swagger/')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'swagger-ui', response.content.lower())

    def test_swagger_json_schema_endpoint(self):
        response = self.client.get('/swagger.json')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response['Content-Type'].startswith('application/json'))
        self.assertIn('paths', response.json())


    def test_swagger_yaml_schema_endpoint(self):
        response = self.client.get('/swagger.yaml')
        self.assertEqual(response.status_code, 200)

    def test_redoc_ui_endpoint(self):
        response = self.client.get('/redoc/')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'redoc', response.content.lower())
