from odoo import api, fields, models


class McpEgress(models.Model):
    _name = "mcp.egress"
    _description = "MCP Egress Budget"
    _order = "name"

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company,
        help="Leave empty to share this budget across every company.")

    daily_row_limit = fields.Integer(
        default=50000,
        help="Rows returned across every read tool in one UTC day. 0 = unlimited.")
    daily_byte_limit = fields.Integer(
        default=50 * 1024 * 1024,
        help="Approx serialised bytes returned across every read tool per day. "
             "0 = unlimited.")
    warn_at_percent = fields.Integer(
        default=80, help="Soft-warn threshold; the key owner gets a digest here.")

    day = fields.Date(help="The UTC day rows_used / bytes_used are counted for.")
    rows_used = fields.Integer(readonly=True)
    bytes_used = fields.Integer(readonly=True)
    usage_percent = fields.Integer(
        compute="_compute_usage_percent", string="Used today (%)",
        help="The higher of the row and byte budget used so far today.")

    policy_ids = fields.One2many("mcp.policy", "egress_id", string="Policies")

    _name_uniq = models.Constraint(
        "UNIQUE (name)", "An egress budget with this name already exists.")

    @api.depends("rows_used", "bytes_used", "daily_row_limit", "daily_byte_limit")
    def _compute_usage_percent(self):
        for budget in self:
            pcts = []
            if budget.daily_row_limit:
                pcts.append(budget.rows_used * 100 // budget.daily_row_limit)
            if budget.daily_byte_limit:
                pcts.append(budget.bytes_used * 100 // budget.daily_byte_limit)
            budget.usage_percent = max(pcts) if pcts else 0

    @staticmethod
    def _utc_day():
        return fields.Datetime.now().date()

    def _account(self, rows, byte_count):
        self.ensure_one()
        today = self._utc_day()
        self.env.cr.execute(
            """
            UPDATE mcp_egress
               SET rows_used  = (CASE WHEN day = %(today)s THEN rows_used  ELSE 0 END) + %(rows)s,
                   bytes_used = (CASE WHEN day = %(today)s THEN bytes_used ELSE 0 END) + %(bytes)s,
                   day = %(today)s
             WHERE id = %(id)s
         RETURNING rows_used, bytes_used
            """,
            {"today": today, "rows": max(int(rows or 0), 0),
             "bytes": max(int(byte_count or 0), 0), "id": self.id},
        )
        rows_used, bytes_used = self.env.cr.fetchone()
        self.invalidate_recordset(["rows_used", "bytes_used", "day"])
        return self._verdict(rows_used, bytes_used)

    def _would_block(self):
        self.ensure_one()
        if self.day == self._utc_day():
            ok, _over_soft, message = self._verdict(self.rows_used, self.bytes_used)
        else:
            ok, _over_soft, message = self._account(0, 0)
        return (not ok), message

    def _verdict(self, rows_used, bytes_used):
        row_cap, byte_cap = self.daily_row_limit, self.daily_byte_limit
        over_row = bool(row_cap) and rows_used >= row_cap
        over_byte = bool(byte_cap) and bytes_used >= byte_cap
        warn = max(self.warn_at_percent or 0, 0)
        soft_row = bool(row_cap) and rows_used * 100 >= row_cap * warn
        soft_byte = bool(byte_cap) and bytes_used * 100 >= byte_cap * warn

        ok = not (over_row or over_byte)
        over_soft = bool(soft_row or soft_byte)
        if not ok:
            if over_row:
                message = ("egress budget '%s' is exhausted for today - %s of %s rows "
                           "returned across read tools; further reads need approval"
                           % (self.name, rows_used, row_cap))
            else:
                message = ("egress budget '%s' is exhausted for today - %s of %s bytes "
                           "returned across read tools; further reads need approval"
                           % (self.name, bytes_used, byte_cap))
        elif over_soft:
            message = "egress budget '%s' is past %d%% of today's read allowance" % (
                self.name, warn)
        else:
            message = ""
        return ok, over_soft, message

    @api.model
    def _cron_reset_daily(self):
        today = self._utc_day()
        self.env.cr.execute(
            "UPDATE mcp_egress SET rows_used = 0, bytes_used = 0, day = %s "
            "WHERE day IS DISTINCT FROM %s",
            (today, today),
        )
        self.env.invalidate_all()
        return True
