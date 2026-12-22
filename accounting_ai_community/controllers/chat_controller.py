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
#############################################################################
"""chat_controller — JSON-RPC endpoints for Ask Your Books and document upload."""
import json
import logging

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)


class AiAccountingController(http.Controller):
    """HTTP controller for AI Accounting frontend interactions."""

    @http.route(
        '/accounting_ai/chat/ask',
        type='json',
        auth='user',
        methods=['POST'],
        csrf=True,
    )
    def chat_ask(self, session_id=None, question='', **kwargs):
        """Process a chat question and return the answer.

        :param session_id: ID of an existing ai.chat.session (or None to create)
        :param question: the user's question text
        :returns: dict {'session_id': int, 'answer': str, 'tool_calls': list}
        """
        if not question or not question.strip():
            return {'error': 'Question cannot be empty.'}

        Session = request.env['ai.chat.session']
        if session_id:
            session = Session.browse(int(session_id))
            if not session.exists() or session.user_id.id != request.env.uid:
                return {'error': 'Session not found or access denied.'}
        else:
            session = Session.create({'name': question[:60]})

        try:
            result = session.action_ask(question.strip())
        except Exception as exc:
            _logger.exception("Chat ask error: %s", exc)
            return {'error': str(exc)}

        return {
            'session_id': session.id,
            'answer': result.get('answer', ''),
            'tool_calls': result.get('tool_calls', []),
        }

    @http.route(
        '/accounting_ai/chat/sessions',
        type='json',
        auth='user',
        methods=['POST'],
        csrf=True,
    )
    def chat_sessions(self, **kwargs):
        """Return the current user's active chat sessions."""
        sessions = request.env['ai.chat.session'].search(
            [('user_id', '=', request.env.uid), ('active', '=', True)],
            order='write_date desc',
            limit=50,
        )
        return [
            {
                'id': s.id,
                'name': s.name,
                'message_count': s.message_count,
            }
            for s in sessions
        ]

    @http.route(
        '/accounting_ai/chat/session_messages',
        type='json',
        auth='user',
        methods=['POST'],
        csrf=True,
    )
    def chat_session_messages(self, session_id, **kwargs):
        """Return messages for a given session."""
        session = request.env['ai.chat.session'].browse(int(session_id))
        if not session.exists() or session.user_id.id != request.env.uid:
            return {'error': 'Session not found or access denied.'}
        return [
            {
                'role': m.role,
                'content': m.content,
                'tool_calls': json.loads(m.tool_calls_json or '[]'),
            }
            for m in session.message_ids.sorted('id')
        ]

    @http.route(
        '/accounting_ai/chat/new_session',
        type='json',
        auth='user',
        methods=['POST'],
        csrf=True,
    )
    def chat_new_session(self, **kwargs):
        """Create and return a new chat session."""
        session = request.env['ai.chat.session'].create({'name': 'New Chat'})
        return {'session_id': session.id, 'name': session.name}

    @http.route(
        '/accounting_ai/chat/archive_session',
        type='json',
        auth='user',
        methods=['POST'],
        csrf=True,
    )
    def chat_archive_session(self, session_id, **kwargs):
        """Archive a chat session."""
        session = request.env['ai.chat.session'].browse(int(session_id))
        if session.exists() and session.user_id.id == request.env.uid:
            session.active = False
        return {'ok': True}
