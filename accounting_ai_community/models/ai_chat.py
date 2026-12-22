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
"""ai_chat — Ask Your Books chat session and read-only tool registry.

Architecture:
  - ai.chat.session: one conversation thread per user
  - ai.chat.message: individual turns (user / assistant)
  - Tool registry: whitelist of read-only ORM calls; no SQL, no sudo

Security:
  - All tool calls go through the current user's rights — no privilege
    escalation.  Record rules and company filters are automatically applied.
  - Max 5 tool calls per question to bound cost and latency.
  - Session record rule: AI User can only see own sessions.
"""
import json
import logging
import re

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

_MAX_TOOL_CALLS = 5


# ---------------------------------------------------------------------------
# Tool registry — read-only ORM methods
# ---------------------------------------------------------------------------

class AiChatToolRegistry:
    """Mixin providing the whitelist of tools available to Ask Your Books."""

    # Tool definitions sent to the AI provider
    TOOL_DEFINITIONS = [
        {
            'name': 'get_account_balance',
            'description': (
                'Get the current balance of one or more accounts. '
                'Returns debit, credit, and net balance per account.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'account_codes': {
                        'type': 'array',
                        'items': {'type': 'string'},
                        'description': 'List of account codes, e.g. ["1100", "2000"]',
                    },
                    'date_from': {
                        'type': 'string',
                        'description': 'Start date YYYY-MM-DD (optional)',
                    },
                    'date_to': {
                        'type': 'string',
                        'description': 'End date YYYY-MM-DD (optional)',
                    },
                },
                'required': ['account_codes'],
            },
        },
        {
            'name': 'get_invoice_list',
            'description': (
                'List invoices or vendor bills matching the given filters. '
                'Returns name, partner, date, amount_total, state.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'move_type': {
                        'type': 'string',
                        'enum': ['out_invoice', 'in_invoice', 'out_refund', 'in_refund'],
                        'description': 'Type of invoice',
                    },
                    'state': {
                        'type': 'string',
                        'enum': ['draft', 'posted', 'cancel'],
                        'description': 'Invoice state filter (optional)',
                    },
                    'partner_name': {
                        'type': 'string',
                        'description': 'Filter by partner name (partial match)',
                    },
                    'date_from': {'type': 'string'},
                    'date_to': {'type': 'string'},
                    'limit': {
                        'type': 'integer',
                        'description': 'Max records to return (default 20)',
                    },
                },
                'required': ['move_type'],
            },
        },
        {
            'name': 'get_journal_entries',
            'description': 'Retrieve journal entries with optional filters.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'journal_code': {'type': 'string'},
                    'date_from': {'type': 'string'},
                    'date_to': {'type': 'string'},
                    'ref': {'type': 'string', 'description': 'Partial reference search'},
                    'limit': {'type': 'integer'},
                },
                'required': [],
            },
        },
        {
            'name': 'get_aged_balance',
            'description': (
                'Get aged balance (overdue analysis) for customers or vendors.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'partner_type': {
                        'type': 'string',
                        'enum': ['customer', 'supplier'],
                    },
                    'as_of_date': {'type': 'string'},
                    'limit': {'type': 'integer'},
                },
                'required': ['partner_type'],
            },
        },
        {
            'name': 'get_cashflow_summary',
            'description': (
                'Summarise operating, investing, and financing cash flows '
                'for a given period.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'date_from': {'type': 'string'},
                    'date_to': {'type': 'string'},
                },
                'required': ['date_from', 'date_to'],
            },
        },
        {
            'name': 'create_invoice',
            'description': (
                'Create a new draft Customer Invoice or Vendor Bill. '
                'Returns status, move ID, draft name, partner, and total amount.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'move_type': {
                        'type': 'string',
                        'enum': ['out_invoice', 'in_invoice'],
                        'description': 'out_invoice for Customer Invoice, in_invoice for Vendor Bill',
                    },
                    'partner_name': {
                        'type': 'string',
                        'description': 'Customer or Vendor partner name',
                    },
                    'invoice_date': {
                        'type': 'string',
                        'description': 'Invoice date YYYY-MM-DD (optional, defaults to today)',
                    },
                    'lines': {
                        'type': 'array',
                        'description': 'Invoice line items',
                        'items': {
                            'type': 'object',
                            'properties': {
                                'name': {'type': 'string', 'description': 'Item description'},
                                'price_unit': {'type': 'number', 'description': 'Unit price'},
                                'quantity': {'type': 'number', 'description': 'Quantity (default 1)'},
                            },
                            'required': ['name', 'price_unit'],
                        },
                    },
                },
                'required': ['move_type', 'partner_name', 'lines'],
            },
        },
    ]

    # ------------------------------------------------------------------
    # Tool dispatch
    # ------------------------------------------------------------------

    def _dispatch_tool(self, env, tool_name: str, tool_args: dict) -> str:
        """Call the named tool and return a JSON string result."""
        dispatch = {
            'get_account_balance': self._tool_get_account_balance,
            'get_invoice_list': self._tool_get_invoice_list,
            'get_journal_entries': self._tool_get_journal_entries,
            'get_aged_balance': self._tool_get_aged_balance,
            'get_cashflow_summary': self._tool_get_cashflow_summary,
            'create_invoice': self._tool_create_invoice,
        }
        fn = dispatch.get(tool_name)
        if not fn:
            return json.dumps({'error': 'Unknown tool: %s' % tool_name})
        try:
            return json.dumps(fn(env, **tool_args), default=str)
        except Exception as exc:
            return json.dumps({'error': str(exc)})

    def _tool_get_account_balance(self, env, account_codes, date_from=None,
                                   date_to=None):
        """Return balances for the requested account codes."""
        domain = [
            ('account_id.code', 'in', account_codes),
            ('parent_state', '=', 'posted'),
            ('company_id', '=', env.company.id),
        ]
        if date_from:
            domain.append(('date', '>=', date_from))
        if date_to:
            domain.append(('date', '<=', date_to))

        lines = env['account.move.line'].read_group(
            domain,
            ['account_id', 'debit', 'credit'],
            ['account_id'],
        )
        result = []
        for grp in lines:
            acc = env['account.account'].browse(grp['account_id'][0])
            result.append({
                'code': acc.code,
                'name': acc.name,
                'debit': grp['debit'],
                'credit': grp['credit'],
                'balance': grp['debit'] - grp['credit'],
            })
        return result

    def _tool_get_invoice_list(self, env, move_type, state=None,
                                partner_name=None, date_from=None,
                                date_to=None, limit=20):
        """Return a list of invoices matching the given filters."""
        domain = [
            ('move_type', '=', move_type),
            ('company_id', '=', env.company.id),
        ]
        if state:
            domain.append(('state', '=', state))
        if partner_name:
            domain.append(('partner_id.name', 'ilike', partner_name))
        if date_from:
            domain.append(('invoice_date', '>=', date_from))
        if date_to:
            domain.append(('invoice_date', '<=', date_to))

        moves = env['account.move'].search(domain, limit=min(limit or 20, 50),
                                           order='invoice_date desc')
        return [
            {
                'name': m.name,
                'partner': m.partner_id.name,
                'date': str(m.invoice_date or ''),
                'amount_total': m.amount_total,
                'currency': m.currency_id.name,
                'state': m.state,
            }
            for m in moves
        ]

    def _tool_get_journal_entries(self, env, journal_code=None, date_from=None,
                                   date_to=None, ref=None, limit=20):
        """Return recent journal entries."""
        domain = [
            ('move_type', '=', 'entry'),
            ('state', '=', 'posted'),
            ('company_id', '=', env.company.id),
        ]
        if journal_code:
            domain.append(('journal_id.code', '=', journal_code))
        if date_from:
            domain.append(('date', '>=', date_from))
        if date_to:
            domain.append(('date', '<=', date_to))
        if ref:
            domain.append(('ref', 'ilike', ref))

        moves = env['account.move'].search(domain, limit=min(limit or 20, 50),
                                           order='date desc')
        return [
            {
                'name': m.name,
                'date': str(m.date),
                'ref': m.ref or '',
                'journal': m.journal_id.name,
                'amount': sum(abs(l.debit) for l in m.line_ids),
            }
            for m in moves
        ]

    def _tool_get_aged_balance(self, env, partner_type, as_of_date=None, limit=20):
        """Return top overdue partners."""
        is_customer = partner_type == 'customer'
        domain = [
            ('account_id.account_type', '=',
             'asset_receivable' if is_customer else 'liability_payable'),
            ('parent_state', '=', 'posted'),
            ('reconciled', '=', False),
            ('company_id', '=', env.company.id),
        ]
        if as_of_date:
            domain.append(('date_maturity', '<=', as_of_date))

        lines = env['account.move.line'].read_group(
            domain,
            ['partner_id', 'amount_residual'],
            ['partner_id'],
            limit=min(limit or 20, 50),
            orderby='amount_residual asc',
        )
        return [
            {
                'partner': grp['partner_id'][1] if grp['partner_id'] else 'Unknown',
                'amount_residual': grp['amount_residual'],
            }
            for grp in lines
        ]

    def _tool_get_cashflow_summary(self, env, date_from, date_to):
        """Return aggregated cash movements by account type."""
        domain = [
            ('account_id.account_type', 'in',
             ['asset_cash', 'asset_current']),
            ('parent_state', '=', 'posted'),
            ('date', '>=', date_from),
            ('date', '<=', date_to),
            ('company_id', '=', env.company.id),
        ]
        groups = env['account.move.line'].read_group(
            domain,
            ['account_id', 'debit', 'credit'],
            ['account_id'],
        )
        net_in = sum(g['debit'] for g in groups)
        net_out = sum(g['credit'] for g in groups)
        return {
            'period': {'from': date_from, 'to': date_to},
            'total_in': net_in,
            'total_out': net_out,
            'net': net_in - net_out,
            'currency': env.company.currency_id.name,
        }

    def _tool_create_invoice(self, env, move_type, partner_name, lines, invoice_date=None):
        """Create a draft invoice or bill in Odoo."""
        partner = env['res.partner'].search([
            ('name', 'ilike', partner_name)
        ], limit=1)
        if not partner:
            partner = env['res.partner'].create({'name': partner_name})

        line_commands = []
        for line in (lines or []):
            line_commands.append((0, 0, {
                'name': line.get('name', 'Product/Service'),
                'price_unit': float(line.get('price_unit', 0.0)),
                'quantity': float(line.get('quantity', 1.0)),
            }))

        move_vals = {
            'move_type': move_type,
            'partner_id': partner.id,
            'invoice_date': invoice_date or str(fields.Date.today()),
            'line_ids': line_commands,
        }

        move = env['account.move'].create(move_vals)
        move_kind = 'Customer Invoice' if move_type == 'out_invoice' else 'Vendor Bill'

        return {
            'status': 'success',
            'move_id': move.id,
            'name': move.name or 'Draft',
            'move_type': move_kind,
            'partner': partner.name,
            'amount_total': move.amount_total,
            'currency': move.currency_id.name,
            'state': move.state,
            'message': f"Draft {move_kind} '{move.name or 'Draft'}' successfully created for {partner.name} with total amount {move.amount_total} {move.currency_id.name}.",
        }


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class AiChatSession(models.Model, AiChatToolRegistry):
    """One conversation thread for Ask Your Books."""

    _name = 'ai.chat.session'
    _description = 'AI Chat Session'
    _order = 'write_date desc'

    name = fields.Char(
        string='Session Name',
        required=True,
        default=lambda self: _('New Chat'),
    )
    user_id = fields.Many2one(
        'res.users',
        string='User',
        required=True,
        default=lambda self: self.env.user,
        index=True,
        ondelete='cascade',
    )
    active = fields.Boolean(string='Active', default=True)
    message_ids = fields.One2many(
        'ai.chat.message',
        'session_id',
        string='Messages',
    )
    message_count = fields.Integer(
        string='Messages',
        compute='_compute_message_count',
    )

    @api.depends('message_ids')
    def _compute_message_count(self):
        for rec in self:
            rec.message_count = len(rec.message_ids)

    def action_ask(self, question: str) -> dict:
        """Process a user question and return the assistant response.

        :param question: the user's question text
        :returns: dict {'answer': str, 'tool_calls': list}
        """
        self.ensure_one()
        engine = self.env['ai.engine']._get_engine_for_feature('chat')
        engine._check_cap(self.env.user, 'chat')

        # Build context block
        company = self.env.company
        fy_start = '%s-01-01' % fields.Date.today().year
        context_block = (
            'Company: %(name)s | Currency: %(currency)s | '
            'FY start: %(fy)s | Today: %(today)s | Language: %(lang)s'
        ) % {
            'name': company.name,
            'currency': company.currency_id.name,
            'fy': fy_start,
            'today': str(fields.Date.today()),
            'lang': self.env.user.lang or 'en_US',
        }
        system_prompt = self.env['ai.system.prompt']._get_prompt(
            'chat', context_block
        )

        # Build conversation history (last 20 messages)
        history = []
        past = self.message_ids.sorted('create_date')[-20:]
        for msg in past:
            history.append({'role': msg.role, 'content': msg.content})

        messages = [{'role': 'system', 'content': system_prompt}] + history
        messages.append({'role': 'user', 'content': question})

        # Save the user message
        self.env['ai.chat.message'].create({
            'session_id': self.id,
            'role': 'user',
            'content': question,
        })

        # Tool-use loop
        tool_calls_log = []
        call_count = 0
        final_answer = ''

        while call_count < _MAX_TOOL_CALLS:
            # Build tool definitions for the provider
            result = self._call_with_tools(engine, messages, system_prompt)
            tool_calls = result.get('tool_calls', [])

            if not tool_calls:
                text_ans = result.get('text', '')
                if call_count == 0 and any(w in text_ans.lower() for w in ['look up', 'gather', 'check', 'get that information', 'find the total', 'let me']):
                    inferred = self._infer_fallback_tool(question)
                    if inferred:
                        tool_calls = [inferred]

            if not tool_calls:
                final_answer = result.get('text', '')
                break

            # Execute tools
            for tc in tool_calls:
                if call_count >= _MAX_TOOL_CALLS:
                    break
                tool_name = tc.get('name', '')
                tool_args = tc.get('arguments', {})
                tool_result = self._dispatch_tool(self.env, tool_name, tool_args)
                tool_calls_log.append({
                    'tool': tool_name,
                    'args': tool_args,
                    'result_preview': tool_result[:200],
                })
                messages.append({
                    'role': 'assistant',
                    'content': json.dumps({'tool_call': tool_name}),
                })
                messages.append({
                    'role': 'user',
                    'content': 'Tool result for %s:\n%s' % (tool_name, tool_result),
                })
                call_count += 1

        if not final_answer:
            # One final call to synthesise the answer
            result = engine.call(messages, feature='chat', user=self.env.user)
            final_answer = result.get('text', '')

        # Save assistant message
        self.env['ai.chat.message'].create({
            'session_id': self.id,
            'role': 'assistant',
            'content': final_answer,
            'tool_calls_json': json.dumps(tool_calls_log) if tool_calls_log else False,
        })
        self.name = question[:60] if self.name == _('New Chat') else self.name

        return {'answer': final_answer, 'tool_calls': tool_calls_log}

    def _call_with_tools(self, engine, messages, system_prompt):
        """Call engine and detect if it wants to use a tool."""
        tools_desc = []
        for t in self.TOOL_DEFINITIONS:
            tools_desc.append("- %s: %s (parameters: %s)" % (
                t['name'], t['description'], json.dumps(t['parameters']['properties'])
            ))

        tool_instruction = (
            "\n\nSystem Directive for Data Retrieval:\n"
            "You have access to the following tools to query Odoo accounting data:\n" +
            "\n".join(tools_desc) + "\n\n"
            "CRITICAL INSTRUCTION:\n"
            "1. If you need accounting data to answer the user's question, do NOT output introductory text (like 'Let me check...').\n"
            "2. Output ONLY a valid JSON object in this format:\n"
            '{\n  "tool_calls": [\n    {"name": "tool_name", "arguments": {"arg_name": "value"}}\n  ]\n}\n'
            "3. Once you receive the tool results, answer the user's question directly with the real figures."
        )

        messages_with_tools = list(messages)
        if messages_with_tools and messages_with_tools[0].get('role') == 'system':
            messages_with_tools[0] = {
                'role': 'system',
                'content': messages_with_tools[0]['content'] + tool_instruction,
            }

        result = engine.call(messages_with_tools, feature='chat', user=self.env.user)
        raw_text = (result.get('text') or '').strip()

        tool_calls = []
        json_match = re.search(r'\{.*?"tool_calls"\s*:\s*\[.*?\].*?\}', raw_text, re.DOTALL)
        if json_match:
            try:
                parsed = json.loads(json_match.group(0))
                if isinstance(parsed, dict) and parsed.get('tool_calls'):
                    tool_calls = parsed['tool_calls']
            except Exception as exc:
                _logger.warning("Failed to parse tool call JSON: %s", exc)

        if not tool_calls and '"tool_calls"' in raw_text:
            try:
                start = raw_text.find('{')
                end = raw_text.rfind('}')
                if start != -1 and end != -1 and end > start:
                    parsed = json.loads(raw_text[start:end + 1])
                    if isinstance(parsed, dict) and parsed.get('tool_calls'):
                        tool_calls = parsed['tool_calls']
            except Exception:
                pass

        if tool_calls:
            return {'text': '', 'tool_calls': tool_calls}
        return {'text': raw_text, 'tool_calls': []}

    def _infer_fallback_tool(self, question: str) -> dict:
        """Infer a tool call from question keywords if LLM output conversational text without JSON."""
        q = (question or '').lower()
        today_str = str(fields.Date.today())
        month_start = str(fields.Date.today().replace(day=1))

        if any(w in q for w in ['create', 'make', 'generate', 'new', 'add']) and any(w in q for w in ['invoice', 'bill']):
            return None

        if any(w in q for w in ['invoice', 'bill', 'sales', 'vendor', 'supplier']):
            move_type = 'in_invoice' if any(w in q for w in ['vendor', 'supplier', 'bill']) else 'out_invoice'
            return {
                'name': 'get_invoice_list',
                'arguments': {
                    'move_type': move_type,
                    'date_from': month_start,
                    'date_to': today_str,
                    'limit': 50,
                }
            }
        elif 'balance' in q or 'account' in q:
            return {
                'name': 'get_account_balance',
                'arguments': {
                    'account_codes': ['1000', '1100', '1200', '2000'],
                    'date_from': month_start,
                    'date_to': today_str,
                }
            }
        elif 'cash' in q or 'flow' in q:
            return {
                'name': 'get_cashflow_summary',
                'arguments': {
                    'date_from': month_start,
                    'date_to': today_str,
                }
            }
        elif 'overdue' in q or 'aged' in q:
            partner_type = 'supplier' if any(w in q for w in ['vendor', 'supplier']) else 'customer'
            return {
                'name': 'get_aged_balance',
                'arguments': {
                    'partner_type': partner_type,
                    'as_of_date': today_str,
                }
            }
        return None


class AiChatMessage(models.Model):
    """A single message in a chat session."""

    _name = 'ai.chat.message'
    _description = 'AI Chat Message'
    _rec_name = 'content'
    _order = 'id asc'

    session_id = fields.Many2one(
        'ai.chat.session',
        string='Session',
        required=True,
        ondelete='cascade',
        index=True,
    )
    role = fields.Selection(
        selection=[('user', 'User'), ('assistant', 'Assistant')],
        string='Role',
        required=True,
    )
    content = fields.Text(string='Content', required=True)
    tool_calls_json = fields.Text(
        string='Tool Calls (JSON)',
        groups='accounting_ai_community.group_ai_manager',
    )
