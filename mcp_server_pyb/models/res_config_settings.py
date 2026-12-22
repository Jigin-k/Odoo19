from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .ai_provider import (API_KEY_PARAM, BASE_URL_PARAM, DEFAULT_MODELS,
                          EMBEDDING_API_KEY_PARAM, EMBEDDING_BASE_URL_PARAM,
                          EMBEDDING_MODEL_PARAM, EMBEDDING_MODELS,
                          EMBEDDING_PROVIDER_PARAM, EMBEDDING_PROVIDERS,
                          MODEL_PARAM, PROVIDER_PARAM, PROVIDERS,
                          RERANK_API_KEY_PARAM, RERANK_BASE_URL_PARAM,
                          RERANK_MODEL_PARAM)

MCP_ENABLED_PARAM = "mcp_server_pyb.enabled"
PUBLIC_URL_PARAM = "mcp_server_pyb.public_url"
ORIGIN_ALLOWLIST_PARAM = "mcp_server_pyb.origin_allowlist"
SESSION_TTL_PARAM = "mcp_server_pyb.session_ttl_minutes"
LOG_RETENTION_PARAM = "mcp_server_pyb.log_retention_days"
PAYLOAD_LOGGING_PARAM = "mcp_server_pyb.payload_logging"
ROTATION_GRACE_PARAM = "mcp_server_pyb.rotation_grace_hours"
OAUTH_ENABLED_PARAM = "mcp_server_pyb.oauth_enabled"
OAUTH_DCR_OPEN_PARAM = "mcp_server_pyb.oauth_dcr_open"


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    mcp_ai_provider = fields.Selection(
        PROVIDERS, "AI Provider", default="anthropic", config_parameter=PROVIDER_PARAM,
        help="Which provider pyb.ai.provider calls for the Copilot and any "
             "LLM-backed tool. Anthropic / OpenAI / Google, or an "
             "OpenAI-compatible endpoint for on-prem data sovereignty.")
    mcp_ai_api_key = fields.Char(
        "AI API Key", config_parameter=API_KEY_PARAM,
        help="Stored as a system parameter in plain text, like most third-party "
             "keys in Odoo. Use a key scoped to this purpose only.")
    mcp_ai_model = fields.Char(
        "AI Model", config_parameter=MODEL_PARAM,
        help="Leave empty for a small, low-cost default per provider (%s)."
             % ", ".join(f"{k}: {v}" for k, v in DEFAULT_MODELS.items() if v))
    mcp_ai_base_url = fields.Char(
        "OpenAI-compatible Base URL", config_parameter=BASE_URL_PARAM,
        help="e.g. http://localhost:11434/v1 for Ollama, or your vLLM / Azure "
             "deployment URL. Only used when the provider is 'OpenAI-compatible'.")

    mcp_ai_embedding_provider = fields.Selection(
        EMBEDDING_PROVIDERS, "Embeddings Provider", config_parameter=EMBEDDING_PROVIDER_PARAM,
        help="Provider for RAG embeddings, independent of the chat provider. "
             "Anthropic has no embeddings API: pick OpenAI, Google, Voyage AI, or "
             "a local OpenAI-compatible endpoint here and keep Claude for chat. "
             "Leave empty to reuse the chat provider (OpenAI / Google only).")
    mcp_ai_embedding_api_key = fields.Char(
        "Embeddings API Key", config_parameter=EMBEDDING_API_KEY_PARAM,
        help="Key for the embeddings provider. Leave empty to reuse the chat API "
             "key - only valid when the embeddings provider is the same vendor as "
             "the chat provider.")
    mcp_ai_embedding_model = fields.Char(
        "Embedding Model", config_parameter=EMBEDDING_MODEL_PARAM,
        help="Leave empty for the embeddings provider's default (%s)."
             % ", ".join(f"{k}: {v}" for k, v in EMBEDDING_MODELS.items() if v))
    mcp_ai_embedding_base_url = fields.Char(
        "Embeddings Base URL", config_parameter=EMBEDDING_BASE_URL_PARAM,
        help="Only for an OpenAI-compatible embeddings endpoint (e.g. "
             "http://localhost:11434/v1 for Ollama, or a LiteLLM proxy). OpenAI, "
             "Google and Voyage AI use their own hosts automatically.")

    mcp_ai_rerank_base_url = fields.Char(
        "Reranker Base URL", config_parameter=RERANK_BASE_URL_PARAM,
        help="Optional. Reorders the retrieved chunks with a cross-encoder, "
             "which usually improves answer quality more than changing the "
             "embedding model. e.g. https://api.jina.ai/v1, "
             "https://api.cohere.com/v2, or http://localhost:8080 for a local "
             "reranker. Leave empty to skip reranking.")
    mcp_ai_rerank_model = fields.Char(
        "Reranker Model", config_parameter=RERANK_MODEL_PARAM,
        help="e.g. jina-reranker-v2-base-multilingual, rerank-v3.5, or "
             "BAAI/bge-reranker-v2-m3 when self-hosting. Required for "
             "reranking to run - there is no default.")
    mcp_ai_rerank_api_key = fields.Char(
        "Reranker API Key", config_parameter=RERANK_API_KEY_PARAM,
        help="Key for the reranker. Leave empty for a local reranker that does "
             "not check one. Never inherited from the chat or embeddings key: "
             "a reranker is a separate service.")

    mcp_enabled = fields.Boolean(
        "Enable the MCP endpoint", config_parameter=MCP_ENABLED_PARAM, default=True)
    mcp_public_url = fields.Char(
        "Public MCP URL", config_parameter=PUBLIC_URL_PARAM,
        help="The exact URL clients connect to, e.g. https://erp.example.com/mcp. "
             "The OAuth protected-resource metadata must echo this verbatim, path "
             "included - the single most common integration failure (plan 5.3).")
    mcp_origin_allowlist = fields.Char(
        "Origin Allowlist", config_parameter=ORIGIN_ALLOWLIST_PARAM,
        help="Whitespace-separated allowed Origin headers (DNS-rebinding guard), "
             "e.g. 'https://claude.ai https://chatgpt.com'. "
             "Empty = allow any (development only).")
    mcp_session_ttl_minutes = fields.Integer(
        "Session TTL (minutes)", config_parameter=SESSION_TTL_PARAM, default=120,
        help="Idle lifetime for a sessioned-revision Mcp-Session-Id.")
    mcp_rotation_grace_hours = fields.Integer(
        "Key Rotation Grace (hours)", config_parameter=ROTATION_GRACE_PARAM, default=24,
        help="A rotated-away bearer secret keeps working this long (plan 5.3).")

    mcp_payload_logging = fields.Boolean(
        "Log call payloads", config_parameter=PAYLOAD_LOGGING_PARAM, default=False,
        help="Off by default for GDPR. Password-shaped keys are always redacted "
             "even when this is on.")
    mcp_log_retention_days = fields.Integer(
        "Log Retention (days)", config_parameter=LOG_RETENTION_PARAM, default=90,
        help="0 keeps rows forever.")

    mcp_oauth_enabled = fields.Boolean(
        "Enable OAuth 2.1", config_parameter=OAUTH_ENABLED_PARAM, default=True,
        help="The in-Odoo authorization server Claude.ai / ChatGPT connectors "
             "require. Bearer keys work regardless of this.")
    mcp_oauth_dcr_open = fields.Boolean(
        "Allow open Dynamic Client Registration", config_parameter=OAUTH_DCR_OPEN_PARAM,
        default=True,
        help="RFC 7591 lets a client register itself with no prior credential - "
             "needed for Claude.ai's 'add by URL' flow. Turn off to require an "
             "admin to pre-create each mcp.oauth.client.")

    _TRUE_DEFAULT_BOOLEAN_PARAMS = (
        ("mcp_enabled", MCP_ENABLED_PARAM),
        ("mcp_oauth_enabled", OAUTH_ENABLED_PARAM),
        ("mcp_oauth_dcr_open", OAUTH_DCR_OPEN_PARAM),
    )

    def set_values(self):
        super().set_values()
        icp = self.env["ir.config_parameter"].sudo()
        for field_name, param in self._TRUE_DEFAULT_BOOLEAN_PARAMS:
            icp.set_param(param, "True" if self[field_name] else "False")

    @api.constrains("mcp_ai_base_url", "mcp_ai_embedding_base_url",
                    "mcp_ai_rerank_base_url")
    def _check_base_url(self):
        for rec in self:
            for raw in (rec.mcp_ai_base_url, rec.mcp_ai_embedding_base_url,
                        rec.mcp_ai_rerank_base_url):
                url = (raw or "").strip()
                if url and not url.startswith(("http://", "https://")):
                    raise ValidationError(self.env._(
                        "A base URL must start with http:// or https://."))

    mcp_native_ai_installed = fields.Boolean(compute="_compute_mcp_native_ai")
    mcp_native_ai_mirrored = fields.Integer(
        "Mirrored tools", compute="_compute_mcp_native_ai")

    def _compute_mcp_native_ai(self):
        installed = self.env["mcp.tool"]._native_ai_installed()
        count = 0
        if installed:
            count = self.env["ir.model.data"].sudo().search_count([
                ("module", "=", "mcp_server_pyb"),
                ("name", "=like", "ai_tool_%"),
                ("model", "=", "ir.actions.server"),
            ])
        for settings in self:
            settings.mcp_native_ai_installed = installed
            settings.mcp_native_ai_mirrored = count

    def action_mcp_mirror_ai_tools(self):
        self.ensure_one()
        self.env["mcp.tool"]._mirror_to_server_actions()
        return True

    def action_mcp_unmirror_ai_tools(self):
        self.ensure_one()
        self.env["mcp.tool"]._unmirror_server_actions()
        return True
