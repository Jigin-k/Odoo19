.. image:: static/description/banner.png
   :target: https://www.cybrosys.com/
   :alt: AI Accounting for Community

AI Accounting for Community — Odoo 19
======================================

.. |badge1| image:: https://img.shields.io/badge/license-LGPL--3-blue
   :target: http://www.gnu.org/licenses/lgpl-3.0-standalone.html
.. |badge2| image:: https://img.shields.io/badge/odoo-v19-brightgreen

|badge1| |badge2|conversion

AI-powered accounting assistant for Odoo 19 Community Edition.
Features
--------

1. **Explain This Entry** — Click "Explain with AI" on any journal entry to
   get a plain-language explanation of what the entry records, why debits and
   credits are placed as they are, and the effect on financial statements.

2. **Smart Entry Label** — A magic-wand button next to the reference field on
   manual journal entries.  Click to get an AI-suggested label that matches
   your journal's style and house abbreviations.

3. **AI Vendor Bill Capture** — Upload PDF or image vendor bills.  AI extracts
   vendor, date, line items, taxes, and totals.  Creates a draft Vendor Bill
   with a colour-coded confidence panel.  Arithmetic is always verified.
   AI never posts — draft only, always.

4. **Receipt-to-Expense Snap** — Same pipeline for purchase receipts.  Works
   from the Odoo mobile app camera.  AI suggests the best expense account.

5. **Ask Your Books** — Conversational AI chat over your own accounting data.
   Fully read-only: AI never creates or modifies records.  Each answer shows
   a collapsible "Data accessed" panel for full transparency.

Supported Providers
-------------------

- OpenAI (GPT-4o, GPT-4o-mini, …)
- Anthropic (Claude 3.5 Sonnet, …)
- Google Gemini (Gemini 1.5 Pro, …)

API keys are stored Fernet-encrypted per company.  Only AI Manager users
can view or change keys.

Configuration
-------------

1. Install the module.
2. Go to **AI Accounting → AI Configuration → AI Engines**.
3. Create at least one engine, select your provider, enter your API key.
4. Assign ``AI User`` group to users who should use the features.
5. Optionally adjust **Settings → Accounting → AI Accounting** for daily
   chat token cap.

Security
--------

- **AI User**: can use all five features.
- **AI Manager**: configures engines and API keys; sees all sessions and usage.
- Session record rule: AI Users can only read their own chat sessions.
- No controller route accepts unauthenticated requests.

Credits
-------

- **Author**: Cybrosys Techno Solutions
- **Website**: https://www.cybrosys.com
- **License**: LGPL-3
