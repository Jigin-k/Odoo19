from odoo import fields, models
from odoo.exceptions import UserError

from ..engine.schema import DOMAIN_HELP
from ..models.mcp_tool_mixin import mcp_tool


class McpToolBizCrm(models.AbstractModel):
    _name = "mcp.tool.biz.crm"
    _description = "MCP Tools: CRM workflows"
    _inherit = "mcp.tool.mixin"

    def _require_crm(self):
        if not self.env["ir.module.module"]._pyb_installed("crm"):
            raise UserError(self.env._("This tool needs the CRM module."))

    @mcp_tool(
        "lead_create", title="Create a lead / opportunity", scopes=("read_write",),
        risk="low", writes=True, crud="create",
        description="Create a CRM lead or opportunity. An emailed-in or web-form "
                    "description is classified untrusted (plan 5.7).",
        params=[
            {"name": "name", "type": "string", "required": True},
            {"name": "partner_id", "type": "integer"},
            {"name": "email_from", "type": "string"},
            {"name": "description", "type": "string"},
            {"name": "expected_revenue", "type": "number"},
            {"name": "as_opportunity", "type": "boolean", "default": False},
        ])
    def lead_create(self, name, partner_id=None, email_from=None, description=None,
                    expected_revenue=None, as_opportunity=False):
        self._require_crm()
        Lead = self.env["crm.lead"]
        Lead.check_access("create")
        vals = {"name": name}
        if partner_id:
            vals["partner_id"] = partner_id
        if email_from:
            vals["email_from"] = email_from
        if description:
            vals["description"] = description
        if expected_revenue is not None:
            vals["expected_revenue"] = expected_revenue
        if as_opportunity:
            vals["type"] = "opportunity"
        lead = Lead.create(vals)
        return {"created": lead,
                "result": {"lead_id": lead.id, "name": lead.display_name, "type": lead.type}}

    @mcp_tool(
        "lead_qualify", title="Qualify a lead", scopes=("read_write",),
        risk="low", writes=True, crud="write",
        description="Promote a lead to an opportunity and/or set its stage and "
                    "expected revenue.",
        params=[
            {"name": "lead_id", "type": "integer", "required": True},
            {"name": "stage_id", "type": "integer"},
            {"name": "expected_revenue", "type": "number"},
        ])
    def lead_qualify(self, lead_id, stage_id=None, expected_revenue=None):
        self._require_crm()
        lead = self.env["crm.lead"].browse(lead_id).exists()
        if not lead:
            raise UserError(self.env._("No CRM lead with id %s.", lead_id))
        lead.check_access("write")
        vals = {}
        if lead.type == "lead":
            vals["type"] = "opportunity"
        if stage_id:
            vals["stage_id"] = stage_id
        if expected_revenue is not None:
            vals["expected_revenue"] = expected_revenue
        if vals:
            lead.write(vals)
        return {"written": lead,
                "result": {"lead_id": lead.id, "type": lead.type,
                           "stage_id": lead.stage_id.id, "stage": lead.stage_id.display_name}}

    @mcp_tool(
        "activity_schedule", title="Schedule an activity", scopes=("read_write",),
        risk="low", writes=True, crud="write",
        description="Schedule a next activity (to-do by default) on any record "
                    "that supports the chatter.",
        params=[
            {"name": "model", "type": "string", "required": True},
            {"name": "id", "type": "integer", "required": True},
            {"name": "summary", "type": "string", "required": True},
            {"name": "date_deadline", "type": "string", "format": "date"},
            {"name": "user_id", "type": "integer"},
        ])
    def activity_schedule(self, model, id, summary, date_deadline=None, user_id=None):
        if model not in self.env:
            raise UserError(self.env._("Unknown model %r", model))
        record = self.env[model].browse(id).exists()
        if not record:
            raise UserError(self.env._("%(model)s#%(id)s not found", model=model, id=id))
        if not hasattr(record, "activity_schedule"):
            raise UserError(self.env._("%s does not support activities.", model))
        record.check_access("write")
        activity = record.activity_schedule(
            act_type_xmlid="mail.mail_activity_data_todo",
            summary=summary,
            date_deadline=date_deadline or fields.Date.context_today(self),
            user_id=user_id or self.env.uid)
        return {"written": record,
                "result": {"model": model, "res_id": id,
                           "activity_id": activity.id if activity else False}}

    @mcp_tool(
        "opportunity_forecast", title="Pipeline forecast", risk="low",
        description="Weighted pipeline value by stage / month / salesperson. "
                    "Read-only - compiled to read_group.",
        params=[
            {"name": "domain", "type": "array", "default": [],
             "description": DOMAIN_HELP},
            {"name": "groupby", "type": "array", "items": {"type": "string"},
             "default": ["stage_id"]},
        ])
    def opportunity_forecast(self, domain=None, groupby=None):
        self._require_crm()
        Lead = self.env["crm.lead"]
        groupby = groupby or ["stage_id"]
        aggregates = ["expected_revenue:sum", "__count"]
        if "prorated_revenue" in Lead._fields:
            aggregates.insert(1, "prorated_revenue:sum")
        rows = Lead._read_group(
            (domain or []) + [("type", "=", "opportunity")],
            groupby=groupby, aggregates=aggregates)
        keys = list(groupby) + aggregates
        return {"model": "crm.lead", "groups": [dict(zip(keys, row)) for row in rows]}
