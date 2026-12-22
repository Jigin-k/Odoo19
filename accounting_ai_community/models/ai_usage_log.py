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
"""ai_usage_log — Token usage and latency audit trail.

Records every AI API call with user, feature, token counts, and latency.
Used for daily cap enforcement (chat) and operational monitoring.
A scheduled action vacuums records older than 90 days.
"""
from collections import defaultdict

from odoo import api, fields, models


class AiUsageLog(models.Model):
    """Immutable audit log of every AI provider call."""

    _name = 'ai.usage.log'
    _description = 'AI Usage Log'
    _order = 'create_date desc'
    _log_access = True  # keep create_date
    _rec_name = 'feature'

    FEATURE_SELECTION = [
        ('explain', 'Explain This Entry'),
        ('label', 'Smart Entry Label'),
        ('bill_capture', 'AI Vendor Bill Capture'),
        ('receipt', 'Receipt-to-Expense Snap'),
        ('chat', 'Ask Your Books'),
    ]

    # ------------------------------------------------------------------
    # Fields
    # ------------------------------------------------------------------

    user_id = fields.Many2one(
        'res.users',
        string='User',
        required=True,
        ondelete='cascade',
        index=True,
    )
    engine_id = fields.Many2one(
        'ai.engine',
        string='Engine',
        ondelete='set null',
    )
    feature = fields.Selection(
        selection=FEATURE_SELECTION,
        string='Feature',
        required=True,
        index=True,
    )
    tokens_in = fields.Integer(string='Tokens In', default=0)
    tokens_out = fields.Integer(string='Tokens Out', default=0)
    tokens_total = fields.Integer(
        string='Total Tokens',
        compute='_compute_tokens_total',
        store=True,
    )
    latency_ms = fields.Integer(string='Latency (ms)', default=0)

    # ------------------------------------------------------------------
    # Compute
    # ------------------------------------------------------------------

    @api.depends('tokens_in', 'tokens_out')
    def _compute_tokens_total(self):
        """Sum input and output tokens."""
        for rec in self:
            rec.tokens_total = rec.tokens_in + rec.tokens_out

    # ------------------------------------------------------------------
    # Dashboard statistics
    # ------------------------------------------------------------------

    @api.model
    def get_dashboard_stats(self):
        """Return aggregated token usage statistics for the dashboard.

        Returns a dict with:
          - totals: overall token / call / latency summary
          - by_feature: list of {feature, label, calls, tokens_total, tokens_in, tokens_out}
          - top_users: list of {name, calls, tokens_total} (top 5)
          - daily_trend: list of {date, tokens_total, calls} for last 7 days
        """
        all_logs = self.search_read(
            [],
            ['feature', 'tokens_in', 'tokens_out', 'tokens_total', 'latency_ms',
             'user_id', 'create_date'],
        )

        # --- overall totals ---
        total_calls = len(all_logs)
        total_tokens = sum(r['tokens_total'] for r in all_logs)
        total_in = sum(r['tokens_in'] for r in all_logs)
        total_out = sum(r['tokens_out'] for r in all_logs)
        avg_latency = (
            round(sum(r['latency_ms'] for r in all_logs) / total_calls)
            if total_calls else 0
        )

        # --- by feature ---
        feature_map = defaultdict(lambda: {'calls': 0, 'tokens_total': 0,
                                           'tokens_in': 0, 'tokens_out': 0})
        feature_labels = dict(self.FEATURE_SELECTION)
        for r in all_logs:
            f = r['feature']
            feature_map[f]['calls'] += 1
            feature_map[f]['tokens_total'] += r['tokens_total']
            feature_map[f]['tokens_in'] += r['tokens_in']
            feature_map[f]['tokens_out'] += r['tokens_out']
        by_feature = [
            {
                'feature': f,
                'label': feature_labels.get(f, f),
                **vals,
            }
            for f, vals in sorted(feature_map.items(),
                                  key=lambda x: -x[1]['tokens_total'])
        ]

        # --- top users (top 5) ---
        user_map = defaultdict(lambda: {'calls': 0, 'tokens_total': 0})
        for r in all_logs:
            uid = r['user_id']
            name = uid[1] if uid else 'Unknown'
            user_map[name]['calls'] += 1
            user_map[name]['tokens_total'] += r['tokens_total']
        top_users = sorted(
            [{'name': k, **v} for k, v in user_map.items()],
            key=lambda x: -x['tokens_total']
        )[:5]

        # --- daily trend: last 7 days ---
        from datetime import datetime, timedelta, timezone
        today = datetime.now(timezone.utc).date()
        day_map = {
            (today - timedelta(days=i)).isoformat(): {'tokens_total': 0, 'calls': 0}
            for i in range(6, -1, -1)
        }
        for r in all_logs:
            cd = r['create_date']
            if cd:
                day_str = (cd.date() if hasattr(cd, 'date') else cd).isoformat()
                if day_str in day_map:
                    day_map[day_str]['tokens_total'] += r['tokens_total']
                    day_map[day_str]['calls'] += 1
        daily_trend = [
            {'date': d, **vals}
            for d, vals in day_map.items()
        ]

        return {
            'totals': {
                'calls': total_calls,
                'tokens_total': total_tokens,
                'tokens_in': total_in,
                'tokens_out': total_out,
                'avg_latency': avg_latency,
            },
            'by_feature': by_feature,
            'top_users': top_users,
            'daily_trend': daily_trend,
        }

    # ------------------------------------------------------------------
    # Scheduled vacuum
    # ------------------------------------------------------------------

    @api.model
    def _vacuum_old_logs(self):
        """Delete usage log entries older than 90 days (called by cron)."""
        cutoff = fields.Datetime.subtract(fields.Datetime.now(), days=90)
        old = self.search([('create_date', '<', cutoff)])
        count = len(old)
        old.unlink()
        if count:
            import logging
            logging.getLogger(__name__).info(
                "AI Usage Log vacuum: deleted %d records older than 90 days.", count
            )
