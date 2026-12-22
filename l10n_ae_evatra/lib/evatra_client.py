# -*- coding: utf-8 -*-
###############################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2026-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Cybrosys Techno Solutions(<https://www.cybrosys.com>)
#
#    This program is under the terms of the Odoo Proprietary License v1.0(OPL-1)
#    It is forbidden to publish, distribute, sublicense, or sell copies of the
#    Software or modified copies of the Software.
#
#    THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
#    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
#    FITNESS FOR A PARTICULAR PURPOSE AND NON INFRINGEMENT. IN NO EVENT SHALL
#    THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,DAMAGES OR OTHER
#    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE,ARISING
#    FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
#    DEALINGS IN THE SOFTWARE.
#
###############################################################################
import datetime
import logging
import requests

from odoo import _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

EVATRA_STAGE_URL = "https://api-stage.evatrauae.com"
EVATRA_PROD_URL = "https://api.evatrauae.com"


class EvatraClient:
    """REST client for the EVATRA UAE E-Invoicing Platform (https://evatra.com/api).

    Handles authentication via API Key + Email (/auth/login), sending documents
    asynchronously in UBL 2.1 JSON or Base64 XML (/invoice/send-document-async-json,
    /invoice/send-document-async), status tracking (/invoice/document-status/{trackingId}),
    and document retrieval (/invoice/get-document/{documentId}/{documentTypes}).
    """

    def __init__(self, base_url=None, api_key=None, email=None, company_id=None, timeout=30):
        """Initialize the EVATRA API client.

        :param base_url: EVATRA API base endpoint URL (stage or production).
        :param api_key: API key generated in the EVATRA portal.
        :param email: Registered user email associated with the API key.
        :param company_id: Unique company identifier (UUID) assigned in EVATRA.
        :param timeout: Network request timeout in seconds (default: 30).
        """
        self.base_url = (base_url or EVATRA_STAGE_URL).rstrip("/")
        self.api_key = api_key
        self.email = email
        self.company_id = company_id
        self.timeout = timeout
        self._token = None
        self._token_expiry = None
        self._session = requests.Session()

    def _get_auth_header(self):
        """Retrieve valid JWT token, authenticating if necessary."""
        if not self._token or (self._token_expiry and datetime.datetime.now() >= self._token_expiry):
            self.login()
        return self._token

    def login(self, force=False):
        """Authenticate with EVATRA API using API Key and registered email.

        POST /auth/login
        Returns JWT token.
        """
        if not self.api_key or not self.email:
            raise UserError(_(
                "Evatra API Key and User Email are required for authentication. "
                "Please configure them in Settings > Accounting > Evatra E-Invoice."
            ))

        url = f"{self.base_url}/auth/login"
        payload = {
            "apiKey": self.api_key,
            "email": self.email,
        }
        headers = {
            "Content-Type": "application/json",
            "accept": "*/*",
        }

        try:
            response = self._session.post(url, json=payload, headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            _logger.exception("Evatra login failed due to network error.")
            raise UserError(_("Could not connect to Evatra API at %(url)s: %(error)s",
                              url=url, error=str(exc)))

        data = self._handle_response(response, context_action="Authentication")
        token = data.get("jwt") or data.get("accessToken") or data.get("token") or (
            data.get("jwtBasicResponse", {}).get("jwt") if isinstance(data.get("jwtBasicResponse"), dict) else None
        )
        if not token:
            # Some responses might return token as string or in other key
            if isinstance(data, str) and len(data) > 20:
                token = data
            else:
                raise UserError(_("Evatra login succeeded but no JWT access token was returned."))

        self._token = token
        # Cache token for 50 minutes (tokens typically valid 1h)
        self._token_expiry = datetime.datetime.now() + datetime.timedelta(minutes=50)
        return self._token

    def send_document_async_json(self, payload):
        """Submit invoice or credit note asynchronously via UBL 2.1 JSON.

        POST /invoice/send-document-async-json
        """
        token = self._get_auth_header()
        url = f"{self.base_url}/invoice/send-document-async-json"
        headers = {
            "Content-Type": "application/json",
            "accept": "*/*",
            "R-Auth": token,
            "Authorization": f"Bearer {token}",
        }

        try:
            response = self._session.post(url, json=payload, headers=headers, timeout=self.timeout)
            if response.status_code == 401:
                # Token may have expired prematurely; re-login and retry once
                token = self.login(force=True)
                headers["R-Auth"] = token
                headers["Authorization"] = f"Bearer {token}"
                response = self._session.post(url, json=payload, headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            _logger.exception("Evatra send-document-async-json failed due to network error.")
            raise UserError(_("Failed to submit document to Evatra API: %(error)s", error=str(exc)))

        return self._handle_response(response, context_action="Submit Document (JSON)")

    def send_document_async(self, payload):
        """Submit document asynchronously via Base64 XML / PDF.

        POST /invoice/send-document-async
        """
        token = self._get_auth_header()
        url = f"{self.base_url}/invoice/send-document-async"
        headers = {
            "Content-Type": "application/json",
            "accept": "*/*",
            "R-Auth": token,
            "Authorization": f"Bearer {token}",
        }

        try:
            response = self._session.post(url, json=payload, headers=headers, timeout=self.timeout)
            if response.status_code == 401:
                token = self.login(force=True)
                headers["R-Auth"] = token
                headers["Authorization"] = f"Bearer {token}"
                response = self._session.post(url, json=payload, headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            _logger.exception("Evatra send-document-async failed due to network error.")
            raise UserError(_("Failed to submit document to Evatra API: %(error)s", error=str(exc)))

        return self._handle_response(response, context_action="Submit Document (Async)")

    def get_document_status(self, tracking_id):
        """Query real-time processing status of a submitted document.

        GET /invoice/document-status/{trackingId}
        """
        if not tracking_id:
            raise UserError(_("Tracking ID is required to check document status."))

        token = self._get_auth_header()
        url = f"{self.base_url}/invoice/document-status/{tracking_id}"
        headers = {
            "accept": "*/*",
            "R-Auth": token,
            "Authorization": f"Bearer {token}",
        }

        try:
            response = self._session.get(url, headers=headers, timeout=self.timeout)
            if response.status_code == 401:
                token = self.login(force=True)
                headers["R-Auth"] = token
                headers["Authorization"] = f"Bearer {token}"
                response = self._session.get(url, headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            _logger.exception("Evatra document-status failed due to network error.")
            raise UserError(_("Failed to fetch document status from Evatra API: %(error)s", error=str(exc)))

        return self._handle_response(response, context_action="Check Status")

    def get_document(self, document_id, doc_types="XML-PDF"):
        """Retrieve Base64-encoded content of an uploaded invoice.

        GET /invoice/get-document/{documentId}/{documentTypes}
        """
        if not document_id:
            raise UserError(_("Document ID is required to retrieve files."))

        token = self._get_auth_header()
        url = f"{self.base_url}/invoice/get-document/{document_id}/{doc_types}"
        headers = {
            "accept": "*/*",
            "R-Auth": token,
            "Authorization": f"Bearer {token}",
        }

        try:
            response = self._session.get(url, headers=headers, timeout=self.timeout)
            if response.status_code == 401:
                token = self.login(force=True)
                headers["R-Auth"] = token
                headers["Authorization"] = f"Bearer {token}"
                response = self._session.get(url, headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            _logger.exception("Evatra get-document failed due to network error.")
            raise UserError(_("Failed to retrieve document from Evatra API: %(error)s", error=str(exc)))

        return self._handle_response(response, context_action="Retrieve Document")

    @staticmethod
    def extract_documents(res):
        """Normalise a get-document response into {'PDF': b64, 'XML': b64, ...}.

        Documented shape: {"documents": [{"file_type": "XML", "data": "<base64>"}]}
        Older/alternative shapes are still accepted.
        """
        files = {}
        items = []
        if isinstance(res, dict):
            items = res.get('documents') or []
            for key, ftype in (('base64Pdf', 'PDF'), ('pdf', 'PDF'), ('pdfContent', 'PDF'),
                               ('base64Xml', 'XML'), ('xml', 'XML'), ('xmlContent', 'XML')):
                if res.get(key) and ftype not in files:
                    files[ftype] = res[key]
        elif isinstance(res, list):
            items = res
        for item in items:
            if not isinstance(item, dict):
                continue
            ftype = (item.get('file_type') or item.get('fileType') or item.get('type')
                     or item.get('documentType') or '').upper()
            content = item.get('data') or item.get('content') or item.get('base64Content')
            if ftype and content and ftype not in files:
                files[ftype] = content
        return files

    def _handle_response(self, response, context_action=""):
        """Process API response, raising UserError on errors."""
        try:
            payload = response.json()
        except ValueError:
            if response.status_code >= 400:
                raise UserError(_(
                    "Evatra API %(action)s failed (HTTP %(status)s): %(body)s",
                    action=context_action,
                    status=response.status_code,
                    body=response.text[:1000],
                ))
            return {"raw_text": response.text}

        if response.status_code >= 400:
            err_msg = ""
            if isinstance(payload, dict):
                err_msg = (
                    payload.get("errorMessage")
                    or payload.get("message")
                    or payload.get("error")
                    or payload.get("errorTitle")
                )
                if payload.get("errors"):
                    err_msg = f"{err_msg}: {payload.get('errors')}"
            if not err_msg:
                err_msg = str(payload)

            raise UserError(_(
                "Evatra API %(action)s failed (HTTP %(status)s): %(message)s",
                action=context_action,
                status=response.status_code,
                message=err_msg,
            ))

        return payload
