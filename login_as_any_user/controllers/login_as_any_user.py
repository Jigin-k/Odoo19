# -*- coding: utf-8 -*-
###############################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2025-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Cybrosys Techno Solutions(odoo@cybrosys.com)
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
###############################################################################
from odoo import http
from odoo.http import request


class UserSwitch(http.Controller):
    """This is a controller to switch user and switch back to admin
        user_switch:
            this function is to check weather the user is admin or not
        switch_admin:
            function to switch back to admin
    """

    @http.route('/switch/user', type='jsonrpc', auth='user')
    def user_switch(self):
        """
            Summary:
                function to check weather the user is admin
            Return:
                weather the current user is admin or not
        """
        return request.env.user._is_admin()

    @http.route('/switch/admin', type='jsonrpc', auth='user')
    def switch_admin(self):
        """
            Summary:
                function to move back to the original admin session.
                Security guards (VULN005 — switch_admin path):
                  1. Current user must NOT already be an admin.
                  2. session['previous_user'] must be set (i.e. an admin
                     legitimately initiated the original switch).
                  3. previous_user must be an active administrator.
                  4. Session key is cleared before switching so it cannot
                     be replayed if anything fails mid-switch.
            Return:
                the home page to be loaded
        """
        session = request.session
        # Guard 1: the current (switched-to) user must not be an admin.
        # This blocks session-key replay attacks where a normal user tries
        # to elevate themselves by forging or reusing 'previous_user'.
        if request.env.user._is_admin():
            return False
        # Guard 2: previous_user must be present in session.
        pre_uid = session.get('previous_user')
        if not pre_uid:
            return False
        pre_user = request.env['res.users'].sudo().browse(pre_uid)
        # Guard 3: previous user must exist, be active, and be an admin.
        if pre_user and pre_user.active and pre_user._is_admin():
            # Guard 4: clear key BEFORE authenticating — prevents replay.
            session.pop('previous_user', None)
            session.authenticate_without_password(request.env.cr.dbname,
                                                  pre_user.login, request.env)
            return {
                'type': 'ir.actions.act_url',
                'url': '/',
                'target': 'self'
            }
        # Key is stale or invalid — clean it up.
        session.pop('previous_user', None)
        return False
