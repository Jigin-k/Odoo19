import odoo
from odoo.tests import HttpCase, tagged
from odoo.http import Request
import base64
import io

@tagged('post_install', '-at_install')
class TestCustomizeSignup(HttpCase):

    @classmethod
    def setUpClass(cls):
        super(TestCustomizeSignup, cls).setUpClass()
        # Enable uninvited signup
        cls.env['res.config.settings'].create({
            'auth_signup_uninvited': 'b2c',
        }).execute()
        
        # Create or get a country for testing
        cls.country = cls.env['res.country'].search([('code', '=', 'ZZ')], limit=1)
        if not cls.country:
            cls.country = cls.env['res.country'].create({
                'name': 'Test Country',
                'code': 'ZZ',
            })

    def test_web_auth_signup_extra_fields(self):
        """Test signup with extra fields: phone, job_position, city, country, and file"""
        
        # Get CSRF token
        self.authenticate(None, None)
        csrf_token = odoo.http.Request.csrf_token(self)
        
        signup_url = '/web/signup'
        login = 'test_signup_extra@example.com'
        name = 'Test User Extra'
        password = 'password123'
        
        # Prepare file data (a tiny transparent PNG)
        file_content = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg==')
        file_io = io.BytesIO(file_content)
        
        payload = {
            'login': login,
            'name': name,
            'password': password,
            'confirm_password': password,
            'csrf_token': csrf_token,
            'phone': '1234567890',
            'job_position': 'Developer',
            'city': 'Test City',
            'country': self.country.id,
        }
        
        files = {
            'file': ('test.png', file_io, 'image/png')
        }

        # Perform signup
        # We use url_open with data and files which triggers multipart/form-data
        response = self.url_open(signup_url, data=payload, files=files)
        
        # Check if signup was successful (redirected to successful login or portal home)
        self.assertEqual(response.status_code, 200)
        self.assertTrue('/web/login_successful' in response.url or '/my' in response.url, 
                        "Should redirect to login successful or portal home")

        # Verify user and partner data
        user = self.env['res.users'].sudo().search([('login', '=', login)], limit=1)
        self.assertTrue(user, "User should be created")
        
        partner = user.partner_id
        self.assertEqual(partner.phone, '1234567890', "Phone should be stored")
        self.assertEqual(partner.function, 'Developer', "Job position should be stored in function field")
        self.assertEqual(partner.city, 'Test City', "City should be stored")
        self.assertEqual(partner.country_id.id, self.country.id, "Country should be stored")
        
        # Verify image was stored
        self.assertTrue(partner.image_1920, "Image should be stored")
        # Check if it's the same image (roughly, Odoo might resize it)
        # But for a 1x1 image it should be fine.

    def test_web_auth_signup_partial_info(self):
        """Test signup with only some extra fields"""
        self.authenticate(None, None)
        csrf_token = odoo.http.Request.csrf_token(self)
        
        login = 'test_signup_partial@example.com'
        payload = {
            'login': login,
            'name': 'Partial User',
            'password': 'password123',
            'confirm_password': 'password123',
            'csrf_token': csrf_token,
            'phone': '9999999999',
            # city, job_position, country, file omitted
        }
        
        self.url_open('/web/signup', data=payload)
        
        user = self.env['res.users'].sudo().search([('login', '=', login)], limit=1)
        self.assertTrue(user)
        self.assertEqual(user.partner_id.phone, '9999999999')
        self.assertFalse(user.partner_id.city)
