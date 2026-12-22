{
    'name': "Odoo MCP Server Advance",
    'version': '19.0.1.1.0',
    'category': 'Extra Tools',
    'summary': "Model Context Protocol server for Odoo: bearer keys AND full OAuth 2.1, "
               "three protocol revisions, a tool registry, reversible AI writes with an "
               "Undo button, audit log, rate limiting and a Playground. No pip installs."
               "Connect Claude, ChatGPT, Cursor & AI Agents | OAuth 2.1 Included | Connect Odoo with Claude OR ANY OTHER AI ASSISTANT | Anthropic | OpenAI",
    'description': """
Odoo MCP Server (PyBeans)
========================

The free Odoo MCP server with OAuth 2.1 built in - and an Undo button.

Connect Claude Desktop, Claude.ai, Claude Mobile, Claude Code, Cursor, VS Code
Copilot, ChatGPT connectors, Gemini CLI and n8n to your Odoo database over the
Model Context Protocol.

What is in this free module
---------------------------
* MCP protocol layer at ``/mcp`` - Streamable HTTP + JSON-RPC 2.0, three
  protocol revisions negotiated per request, plus the legacy ``/mcp/sse``
  transport so this is a drop-in replacement for older servers.
* Authentication, both paths free: hashed bearer keys with rotation-with-grace,
  and a small OAuth 2.1 authorization server (Dynamic Client Registration,
  PKCE S256, refresh-token rotation, opaque DB-backed tokens - no PyJWT).
* A tool registry - one ``@mcp_tool`` implementation reachable from external
  MCP clients, the in-Odoo Copilot and scheduled agents alike.
* The read tool catalogue: discovery, search, read, ``read_group``, reports,
  gated CSV/XLSX export, and ``odoo://`` resource URIs for binary fields.
* Governance: a single ``mcp.policy`` enforcement point (surface, tool, model,
  field and domain scoping), PII field deny defaults that redact ``vat`` /
  ``iban`` / ... out of every read, and per-day row + byte egress budgets that
  trip a runaway read into an approval instead of a data dump.
* The safe-write change-set engine: every write runs inside a PostgreSQL
  savepoint, produces a field-level diff, can be previewed-and-rolled-back or
  committed with a recorded inverse, and undone from an "AI Changes" screen.
* The trust boundary: content is classified trusted / internal / untrusted
  where it enters context, and a thread that has read untrusted content drops
  to a low risk ceiling so untrusted content can never silently commit a change.
* Business-workflow tools across sales, invoicing, inventory, CRM and
  project / timesheets / time off.
* Background job queue (``mcp.task``): a slow tool returns a handle and runs
  on a cron, re-authorised at run time, served as the protocol's ``tasks/*``
  methods. The ``submit_job`` / ``get_job_status`` / ``get_job_result`` /
  ``cancel_job`` *tools* ship in AI Copilot & Studio.
* Audit log, token-bucket rate limiting (no Redis required), origin allowlist,
  a per-key IP allowlist (addresses and CIDR ranges, IPv4 + IPv6),
  and an OWL Playground with a client-config generator.
* No-code extensibility: publish an ``ir.actions.server`` as an MCP tool from
  the UI, author reusable prompt templates that appear as slash commands in
  Claude, and pin an ``odoo://`` resource (a file or field) for a client to
  fetch on demand.

Zero external Python dependencies. Works on Odoo.sh out of the box.
""",
    'author': "PyBeans",
    'website': "https://www.pybeans.com",
    'support': "support@pybeans.com",
    'license': 'LGPL-3',
    'price': 0.0,
    'currency': 'USD',
    'depends': ['base', 'base_setup', 'web', 'mail'],
    'external_dependencies': {'python': []},
    'data': [
        'security/mcp_security.xml',
        'security/ir.model.access.csv',
        'data/mcp_policy_data.xml',
        'data/mcp_trust_rule_data.xml',
        'data/mcp_cron.xml',
        'views/mcp_key_views.xml',
        'views/mcp_policy_views.xml',
        'views/mcp_trust_rule_views.xml',
        'views/mcp_egress_views.xml',
        'views/mcp_tool_views.xml',
        'views/mcp_prompt_views.xml',
        'views/mcp_resource_views.xml',
        'views/mcp_oauth_views.xml',
        'views/mcp_oauth_templates.xml',
        'views/mcp_changeset_views.xml',
        'views/mcp_log_views.xml',
        'views/mcp_task_views.xml',
        'views/mcp_docs_templates.xml',
        'views/res_config_settings_views.xml',
        'views/mcp_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'mcp_server_pyb/static/src/playground/**/*.js',
            'mcp_server_pyb/static/src/playground/**/*.xml',
            'mcp_server_pyb/static/src/playground/**/*.scss',
        ],
    },
    'images': ['static/description/banner.jpg'],
    'installable': True,
    'application': True,
    'auto_install': False,
    'live_test_url': 'https://www.pybeans.com/book-service',
}
