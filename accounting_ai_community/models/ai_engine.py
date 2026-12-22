# -*- coding: utf-8 -*-
#############################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2025-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Cybrosys Techno Solutions(<https://www.cybrosys.com>)
#
#    You can modify it under the terms of the GNU LESSER
#    GENERAL PUBLIC LICENSE (LGPL v3), Version 3.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU LESSER GENERAL PUBLIC LICENSE (LGPL v3) for more details.
#
#    You should have received a copy of the GNU LESSER GENERAL PUBLIC LICENSE
#    (LGPL v3) along with this program.
#    If not, see <http://www.gnu.org/licenses/>.
#
#############################################################################
"""ai_engine — Shared AI provider abstraction layer.

Exposes a single public call() method used by all five Phase-1 features.
Provider adapters (OpenAI, Anthropic, Gemini) are private methods; all HTTP
is done via the ``requests`` library with explicit timeouts and one retry on
429/5xx.  API keys are stored encrypted with Fernet; the encryption key is
derived from a per-company secret kept in ir.config_parameter.

Security note: prompts containing financial data are never logged at INFO
level — only token counts and latency are logged at INFO; full prompt/response
appear at DEBUG only.
"""
import base64
import json
import logging
import os
import time

import requests

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Encryption helpers
# ---------------------------------------------------------------------------

def _get_fernet():
    """Return a Fernet instance, lazily importing cryptography."""
    try:
        from cryptography.fernet import Fernet
        return Fernet
    except ImportError as exc:
        raise UserError(_(
            "The 'cryptography' Python package is required for AI Accounting. "
            "Please install it: pip install cryptography"
        )) from exc


def _derive_fernet_key(secret: str) -> bytes:
    """Derive a 32-byte URL-safe base64 Fernet key from an arbitrary secret."""
    import hashlib
    digest = hashlib.sha256(secret.encode()).digest()
    return base64.urlsafe_b64encode(digest)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

PROVIDER_OPENAI = 'openai'
PROVIDER_ANTHROPIC = 'anthropic'
PROVIDER_GEMINI = 'gemini'

FEATURE_EXPLAIN = 'explain'
FEATURE_LABEL = 'label'
FEATURE_BILL_CAPTURE = 'bill_capture'
FEATURE_RECEIPT = 'receipt'
FEATURE_CHAT = 'chat'
FEATURE_ALL = 'all'

_TIMEOUT_VISION = 120
_TIMEOUT_TEXT = 60

_DEFAULT_MODELS = {
    PROVIDER_OPENAI: 'gpt-4o',
    PROVIDER_ANTHROPIC: 'claude-3-5-sonnet-20241022',
    PROVIDER_GEMINI: 'gemini-1.5-pro',
}

_OPENAI_API_BASE = 'https://api.openai.com/v1'
_ANTHROPIC_API_BASE = 'https://api.anthropic.com/v1'
_GEMINI_API_BASE = 'https://generativelanguage.googleapis.com/v1beta'


class AiEngine(models.Model):
    """AI provider engine configuration.

    Each record represents one configured AI provider (OpenAI, Anthropic, or
    Gemini) that can be assigned to one or more feature classes.  The API key
    is stored Fernet-encrypted and is only readable by AI Manager group users.
    """

    _name = 'ai.engine'
    _description = 'AI Engine Configuration'
    _order = 'sequence, name'

    # ------------------------------------------------------------------
    # Fields
    # ------------------------------------------------------------------

    sequence = fields.Integer(string='Sequence', default=10)
    name = fields.Char(
        string='Engine Name',
        required=True,
        help="Human-readable label, e.g. 'GPT-4o (Production)'.",
    )
    provider = fields.Selection(
        selection=[
            (PROVIDER_OPENAI, 'OpenAI'),
            (PROVIDER_ANTHROPIC, 'Anthropic'),
            (PROVIDER_GEMINI, 'Google Gemini'),
        ],
        string='Provider',
        required=True,
        default=PROVIDER_OPENAI,
    )
    model_name = fields.Char(
        string='Model Name',
        required=True,
        help="Provider model identifier, e.g. 'gpt-4o' or 'claude-3-5-sonnet-20241022'.",
    )
    api_key_encrypted = fields.Char(
        string='API Key (encrypted)',
        groups='accounting_ai_community.group_ai_manager',
        copy=False,
        help="API key stored encrypted. Only AI Managers can view or edit this field.",
    )
    feature_class = fields.Selection(
        selection=[
            (FEATURE_EXPLAIN, 'Explain This Entry'),
            (FEATURE_LABEL, 'Smart Entry Label'),
            (FEATURE_BILL_CAPTURE, 'Bill Capture'),
            (FEATURE_RECEIPT, 'Receipt Snap'),
            (FEATURE_CHAT, 'Ask Your Books'),
            (FEATURE_ALL, 'All Features'),
        ],
        string='Feature Class',
        required=True,
        default=FEATURE_ALL,
        help="Assign this engine to specific features or to all features.",
    )
    active = fields.Boolean(string='Active', default=True)
    notes = fields.Text(string='Notes')

    # Computed display
    provider_display = fields.Char(
        string='Provider',
        compute='_compute_provider_display',
        store=False,
    )

    # ------------------------------------------------------------------
    # Compute
    # ------------------------------------------------------------------

    @api.depends('provider', 'model_name')
    def _compute_provider_display(self):
        """Compute a display label combining provider and model."""
        labels = {
            PROVIDER_OPENAI: 'OpenAI',
            PROVIDER_ANTHROPIC: 'Anthropic',
            PROVIDER_GEMINI: 'Gemini',
        }
        for rec in self:
            rec.provider_display = '%s / %s' % (
                labels.get(rec.provider, rec.provider),
                rec.model_name or '—',
            )

    # ------------------------------------------------------------------
    # Onchange
    # ------------------------------------------------------------------

    @api.onchange('provider')
    def _onchange_provider(self):
        """Pre-fill the default model name when the provider changes."""
        if self.provider and not self.model_name:
            self.model_name = _DEFAULT_MODELS.get(self.provider, '')

    # ------------------------------------------------------------------
    # ORM overrides — auto-encrypt api_key_encrypted on save
    # ------------------------------------------------------------------

    @staticmethod
    def _looks_encrypted(value: str) -> bool:
        """Return True if value already looks like a Fernet token.

        Fernet tokens are URL-safe base64 strings that, when decoded,
        start with the byte 0x80. The base64 representation of 0x80 is
        'gA', so all valid Fernet tokens begin with 'gAAAAA'.
        """
        return bool(value) and value.startswith('gAAAAA')

    def _encrypt_key_if_plaintext(self, vals: dict) -> dict:
        """Encrypt api_key_encrypted in vals if it looks like plaintext."""
        raw = vals.get('api_key_encrypted')
        if raw and not self._looks_encrypted(raw):
            try:
                Fernet = _get_fernet()
                key = self._get_encryption_key()
                fernet = Fernet(key)
                vals['api_key_encrypted'] = fernet.encrypt(raw.encode()).decode()
            except Exception:
                pass  # cryptography not installed; will raise UserError on connection test
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._encrypt_key_if_plaintext(v) for v in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        vals = self._encrypt_key_if_plaintext(vals)
        return super().write(vals)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @api.model
    def _get_engine_for_feature(self, feature):
        """Return the best active engine for a given feature.

        Preference order: feature-specific engine > all-features engine.
        Raises UserError if none is configured.
        """
        engine = self.search(
            [('feature_class', '=', feature), ('active', '=', True)],
            limit=1,
            order='sequence, id',
        )
        if not engine:
            engine = self.search(
                [('feature_class', '=', FEATURE_ALL), ('active', '=', True)],
                limit=1,
                order='sequence, id',
            )
        if not engine:
            raise UserError(_(
                "No active AI engine is configured for the '%(feature)s' feature. "
                "Please go to AI Accounting → AI Engines and configure at least one engine.",
                feature=feature,
            ))
        return engine

    def call(self, messages, *, json_schema=None, attachments=None,
             max_tokens=None, feature=None, user=None):
        """Call the AI provider with a list of messages.

        :param messages: list of dicts ``{'role': str, 'content': str|list}``
        :param json_schema: if set, enforce strict JSON output matching this
            JSON Schema dict.  Uses provider-native structured output.
        :param attachments: list of dicts ``{'data': bytes, 'mime_type': str}``
            for vision/document inputs.
        :param max_tokens: override default max tokens.
        :param feature: feature name for usage logging.
        :param user: res.users record for cap checking and usage logging.
        :returns: dict ``{'text': str, 'json': dict|None, 'usage': {'in': int, 'out': int}}``
        :raises UserError: on provider errors or cap exceeded.
        """
        self.ensure_one()
        if feature and user:
            self._check_cap(user, feature)

        api_key = self._decrypt_api_key()
        has_attachments = bool(attachments)
        timeout = _TIMEOUT_VISION if has_attachments else _TIMEOUT_TEXT

        t_start = time.monotonic()
        try:
            if self.provider == PROVIDER_OPENAI:
                result = self._call_openai(
                    api_key, messages, json_schema=json_schema,
                    attachments=attachments, max_tokens=max_tokens,
                    timeout=timeout,
                )
            elif self.provider == PROVIDER_ANTHROPIC:
                result = self._call_anthropic(
                    api_key, messages, json_schema=json_schema,
                    attachments=attachments, max_tokens=max_tokens,
                    timeout=timeout,
                )
            elif self.provider == PROVIDER_GEMINI:
                result = self._call_gemini(
                    api_key, messages, json_schema=json_schema,
                    attachments=attachments, max_tokens=max_tokens,
                    timeout=timeout,
                )
            else:
                raise UserError(_("Unknown AI provider: %s") % self.provider)
        except UserError:
            raise
        except Exception as exc:
            raise UserError(
                _("AI provider error (%s): %s") % (self.provider, str(exc))
            ) from exc

        latency_ms = int((time.monotonic() - t_start) * 1000)
        _logger.info(
            "AI call: engine=%s feature=%s tokens_in=%s tokens_out=%s latency_ms=%s",
            self.name, feature,
            result['usage']['in'], result['usage']['out'], latency_ms,
        )

        if feature and user:
            self.env['ai.usage.log'].sudo().create({
                'user_id': user.id,
                'engine_id': self.id,
                'feature': feature,
                'tokens_in': result['usage']['in'],
                'tokens_out': result['usage']['out'],
                'latency_ms': latency_ms,
            })

        return result

    def action_test_connection(self):
        """Test the provider connection with a minimal ping call."""
        self.ensure_one()
        try:
            result = self.call(
                messages=[{'role': 'user', 'content': 'Reply with the word PONG only.'}],
                max_tokens=10,
            )
            response_text = result.get('text', '')
        except UserError as exc:
            raise UserError(_("Connection test FAILED:\n%s") % str(exc)) from exc

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Connection Successful'),
                'message': _("Provider responded: %s") % response_text[:100],
                'type': 'success',
                'sticky': False,
            },
        }

    # ------------------------------------------------------------------
    # Key encryption / decryption
    # ------------------------------------------------------------------

    def _get_encryption_secret(self) -> str:
        """Return the raw secret string used to derive the Fernet key."""
        params = self.env['ir.config_parameter'].sudo()
        secret = params.get_param('accounting_ai_community.fernet_secret')
        if not secret:
            # Fallback for backwards compatibility if company-keyed secret existed
            company_id = self.env.company.id if self.env.company else 1
            old_param_key = 'accounting_ai_community.fernet_secret_%d' % company_id
            secret = params.get_param(old_param_key)
            if not secret:
                secret = base64.urlsafe_b64encode(os.urandom(32)).decode()
            params.set_param('accounting_ai_community.fernet_secret', secret)
        return secret

    def _get_encryption_key(self) -> bytes:
        """Return the Fernet encryption key."""
        return _derive_fernet_key(self._get_encryption_secret())

    def set_api_key(self, plaintext_key: str):
        """Encrypt and store the API key."""
        self.ensure_one()
        if not plaintext_key:
            self.api_key_encrypted = False
            return
        Fernet = _get_fernet()
        fernet = Fernet(self._get_encryption_key())
        encrypted = fernet.encrypt(plaintext_key.encode()).decode()
        self.api_key_encrypted = encrypted

    def _decrypt_api_key(self) -> str:
        """Decrypt and return the plaintext API key."""
        self.ensure_one()
        raw = self.api_key_encrypted
        if not raw:
            raise UserError(_(
                "No API key configured for engine '%s'. "
                "Please add a key in AI Accounting → AI Engines."
            ) % self.name)

        # If the stored string is plaintext (not Fernet-encrypted), encrypt it now
        if not self._looks_encrypted(raw):
            self.set_api_key(raw)
            return raw

        try:
            Fernet = _get_fernet()
            key = self._get_encryption_key()
            fernet = Fernet(key)
            return fernet.decrypt(raw.encode()).decode()
        except Exception as exc:
            raise UserError(_(
                "Failed to decrypt API key for engine '%s'. "
                "The key may have been stored with a different encryption secret. "
                "Please re-enter and save your API key in AI Accounting → AI Engines."
            ) % self.name) from exc

    # ------------------------------------------------------------------
    # Usage cap
    # ------------------------------------------------------------------

    def _check_cap(self, user, feature):
        """Check daily usage cap for chat feature.  Raises UserError if exceeded."""
        if feature != FEATURE_CHAT:
            return  # only chat is capped in Phase 1
        cap = int(self.env['ir.config_parameter'].sudo().get_param(
            'accounting_ai_community.chat_daily_token_cap', default=100000
        ))
        today_usage = self.env['ai.usage.log'].sudo().search([
            ('user_id', '=', user.id),
            ('feature', '=', FEATURE_CHAT),
            ('create_date', '>=', fields.Date.today()),
        ])
        used = sum(r.tokens_in + r.tokens_out for r in today_usage)
        if used >= cap:
            raise UserError(_(
                "Daily AI chat token limit reached (%(used)s / %(cap)s). "
                "The limit resets at midnight.",
                used=used, cap=cap,
            ))

    # ------------------------------------------------------------------
    # Provider adapters
    # ------------------------------------------------------------------

    def _call_openai(self, api_key, messages, *, json_schema=None,
                     attachments=None, max_tokens=None, timeout=_TIMEOUT_TEXT):
        """Call the OpenAI Chat Completions API."""
        url = '%s/chat/completions' % _OPENAI_API_BASE
        headers = {
            'Authorization': 'Bearer %s' % api_key,
            'Content-Type': 'application/json',
        }
        prepared_messages = self._prepare_messages_openai(messages, attachments)
        payload = {
            'model': self.model_name,
            'messages': prepared_messages,
            'max_tokens': max_tokens or 1500,
        }
        if json_schema:
            payload['response_format'] = self._get_json_schema_payload(
                PROVIDER_OPENAI, json_schema
            )

        response = self._http_post(url, headers, payload, timeout)
        choice = response['choices'][0]
        text = choice['message']['content'] or ''
        usage = response.get('usage', {})
        parsed_json = None
        if json_schema:
            parsed_json = json.loads(text)
        return {
            'text': text,
            'json': parsed_json,
            'usage': {
                'in': usage.get('prompt_tokens', 0),
                'out': usage.get('completion_tokens', 0),
            },
        }

    def _prepare_messages_openai(self, messages, attachments):
        """Prepare messages for OpenAI, embedding attachments as base64."""
        if not attachments:
            return messages
        result = []
        for msg in messages:
            if msg['role'] != 'user' or not attachments:
                result.append(msg)
                continue
            content_parts = []
            for att in attachments:
                mime = att.get('mime_type', 'application/pdf')
                b64 = base64.b64encode(att['data']).decode()
                content_parts.append({
                    'type': 'image_url' if mime.startswith('image/') else 'text',
                    'image_url': {
                        'url': 'data:%s;base64,%s' % (mime, b64),
                    } if mime.startswith('image/') else None,
                    'text': '[Document attached]' if not mime.startswith('image/') else None,
                })
                if not mime.startswith('image/'):
                    # For PDFs use file content part
                    content_parts[-1] = {
                        'type': 'file',
                        'file': {
                            'filename': att.get('filename', 'document.pdf'),
                            'file_data': 'data:%s;base64,%s' % (mime, b64),
                        },
                    }
            content_parts.append({'type': 'text', 'text': msg['content']})
            result.append({'role': 'user', 'content': content_parts})
        return result

    def _call_anthropic(self, api_key, messages, *, json_schema=None,
                        attachments=None, max_tokens=None, timeout=_TIMEOUT_TEXT):
        """Call the Anthropic Messages API."""
        url = '%s/messages' % _ANTHROPIC_API_BASE
        headers = {
            'x-api-key': api_key,
            'anthropic-version': '2023-06-01',
            'Content-Type': 'application/json',
        }
        # Separate system from user messages
        system_text = ''
        user_messages = []
        for msg in messages:
            if msg['role'] == 'system':
                system_text += msg['content'] + '\n'
            else:
                user_messages.append(msg)

        prepared = self._prepare_messages_anthropic(user_messages, attachments)
        payload = {
            'model': self.model_name,
            'max_tokens': max_tokens or 1500,
            'messages': prepared,
        }
        if system_text:
            payload['system'] = system_text.strip()

        if json_schema:
            # Anthropic: use tool-use with a single tool equal to the schema
            payload['tools'] = [self._get_json_schema_payload(
                PROVIDER_ANTHROPIC, json_schema
            )]
            payload['tool_choice'] = {'type': 'tool', 'name': 'structured_output'}

        response = self._http_post(url, headers, payload, timeout)
        usage = response.get('usage', {})
        parsed_json = None
        text = ''

        if json_schema:
            # Extract tool_use block
            for block in response.get('content', []):
                if block.get('type') == 'tool_use':
                    parsed_json = block.get('input', {})
                    text = json.dumps(parsed_json)
                    break
        else:
            for block in response.get('content', []):
                if block.get('type') == 'text':
                    text = block.get('text', '')
                    break

        return {
            'text': text,
            'json': parsed_json,
            'usage': {
                'in': usage.get('input_tokens', 0),
                'out': usage.get('output_tokens', 0),
            },
        }

    def _prepare_messages_anthropic(self, messages, attachments):
        """Prepare messages for Anthropic, embedding document blocks."""
        if not attachments:
            return messages
        result = []
        for msg in messages:
            if msg['role'] != 'user' or not attachments:
                result.append(msg)
                continue
            content_parts = []
            for att in attachments:
                mime = att.get('mime_type', 'application/pdf')
                b64 = base64.b64encode(att['data']).decode()
                if mime.startswith('image/'):
                    content_parts.append({
                        'type': 'image',
                        'source': {
                            'type': 'base64',
                            'media_type': mime,
                            'data': b64,
                        },
                    })
                else:
                    content_parts.append({
                        'type': 'document',
                        'source': {
                            'type': 'base64',
                            'media_type': mime,
                            'data': b64,
                        },
                    })
            content_parts.append({'type': 'text', 'text': msg['content']})
            result.append({'role': 'user', 'content': content_parts})
        return result

    def _call_gemini(self, api_key, messages, *, json_schema=None,
                     attachments=None, max_tokens=None, timeout=_TIMEOUT_TEXT):
        """Call the Google Gemini generateContent API."""
        model = self.model_name or _DEFAULT_MODELS[PROVIDER_GEMINI]
        url = '%s/models/%s:generateContent?key=%s' % (
            _GEMINI_API_BASE, model, api_key
        )
        headers = {'Content-Type': 'application/json'}

        contents = self._prepare_contents_gemini(messages, attachments)
        payload = {
            'contents': contents,
            'generationConfig': {
                'maxOutputTokens': max_tokens or 1500,
            },
        }
        if json_schema:
            payload['generationConfig'].update(
                self._get_json_schema_payload(PROVIDER_GEMINI, json_schema)
            )

        response = self._http_post(url, headers, payload, timeout)
        candidate = response.get('candidates', [{}])[0]
        parts = candidate.get('content', {}).get('parts', [{}])
        text = parts[0].get('text', '') if parts else ''
        usage = response.get('usageMetadata', {})
        parsed_json = None
        if json_schema and text:
            parsed_json = json.loads(text)

        return {
            'text': text,
            'json': parsed_json,
            'usage': {
                'in': usage.get('promptTokenCount', 0),
                'out': usage.get('candidatesTokenCount', 0),
            },
        }

    def _prepare_contents_gemini(self, messages, attachments):
        """Prepare Gemini contents array, embedding inline_data blobs."""
        contents = []
        for msg in messages:
            role = 'model' if msg['role'] == 'assistant' else 'user'
            if role == 'user' and attachments:
                parts = []
                for att in attachments:
                    mime = att.get('mime_type', 'application/pdf')
                    b64 = base64.b64encode(att['data']).decode()
                    parts.append({
                        'inline_data': {'mime_type': mime, 'data': b64}
                    })
                parts.append({'text': msg['content']})
                contents.append({'role': role, 'parts': parts})
            else:
                if msg['role'] == 'system':
                    # Gemini doesn't have a system role; prepend to first user
                    contents.append({
                        'role': 'user',
                        'parts': [{'text': msg['content']}],
                    })
                    contents.append({
                        'role': 'model',
                        'parts': [{'text': 'Understood. I will follow these instructions.'}],
                    })
                else:
                    contents.append({
                        'role': role,
                        'parts': [{'text': msg['content']}],
                    })
        return contents

    # ------------------------------------------------------------------
    # JSON schema payload translator
    # ------------------------------------------------------------------

    @staticmethod
    def _make_schema_strict(schema: dict) -> dict:
        """Recursively patch a JSON Schema so it satisfies OpenAI Structured
        Outputs requirements:

        * Every ``object`` node must have ``additionalProperties: false``.
        * Every property of an ``object`` must appear in ``required``.

        The original dict is NOT mutated — a deep copy is returned.
        """
        import copy
        schema = copy.deepcopy(schema)

        def _patch(node):
            if not isinstance(node, dict):
                return node
            node_type = node.get('type')
            if node_type == 'object':
                props = node.get('properties', {})
                # Ensure all properties are required
                node['required'] = list(props.keys())
                node['additionalProperties'] = False
                # Recurse into each property value
                for key in props:
                    props[key] = _patch(props[key])
            elif node_type == 'array':
                if 'items' in node:
                    node['items'] = _patch(node['items'])
            return node

        return _patch(schema)

    def _get_json_schema_payload(self, provider, schema):
        """Translate a JSON Schema dict into provider-native structured output."""
        if provider == PROVIDER_OPENAI:
            return {
                'type': 'json_schema',
                'json_schema': {
                    'name': 'structured_output',
                    'strict': True,
                    'schema': self._make_schema_strict(schema),
                },
            }
        elif provider == PROVIDER_ANTHROPIC:
            return {
                'name': 'structured_output',
                'description': 'Return data in the specified JSON schema.',
                'input_schema': schema,
            }
        elif provider == PROVIDER_GEMINI:
            return {
                'responseMimeType': 'application/json',
                'responseSchema': schema,
            }
        return {}

    # ------------------------------------------------------------------
    # HTTP helper
    # ------------------------------------------------------------------

    def _http_post(self, url, headers, payload, timeout):
        """POST to URL with one retry on 429/5xx."""
        _logger.debug("AI HTTP POST %s (payload size ~%d bytes)",
                      url.split('?')[0], len(json.dumps(payload)))
        for attempt in range(2):
            try:
                resp = requests.post(
                    url, headers=headers,
                    data=json.dumps(payload),
                    timeout=timeout,
                )
            except requests.Timeout as exc:
                raise UserError(
                    _("AI provider timed out after %s seconds.") % timeout
                ) from exc
            except requests.ConnectionError as exc:
                raise UserError(
                    _("Could not connect to AI provider. Check your internet connection.")
                ) from exc

            if resp.status_code == 200:
                try:
                    return resp.json()
                except ValueError as exc:
                    raise UserError(
                        _("AI provider returned invalid JSON: %s") % resp.text[:200]
                    ) from exc

            if resp.status_code in (429, 500, 502, 503, 504) and attempt == 0:
                _logger.warning(
                    "AI provider returned %s — retrying in 2s", resp.status_code
                )
                time.sleep(2)
                continue

            # Parse error body for a clean message
            try:
                err_body = resp.json()
                err_msg = (
                    err_body.get('error', {}).get('message')
                    or err_body.get('message')
                    or str(err_body)
                )
            except ValueError:
                err_msg = resp.text[:300]

            provider_label = dict(self._fields['provider'].selection).get(
                self.provider, self.provider
            )
            raise UserError(
                _("%(provider)s API error (%(status)s): %(msg)s — "
                  "Check AI Accounting settings.",
                  provider=provider_label,
                  status=resp.status_code,
                  msg=err_msg)
            )
        raise UserError(_("AI provider failed after retry."))
