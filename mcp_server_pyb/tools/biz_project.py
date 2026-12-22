from odoo import fields, models
from odoo.exceptions import UserError

from ..models.mcp_tool_mixin import mcp_tool


class McpToolBizProject(models.AbstractModel):
    _name = "mcp.tool.biz.project"
    _description = "MCP Tools: Project / HR workflows"
    _inherit = "mcp.tool.mixin"

    def _require(self, module, label):
        if not self.env["ir.module.module"]._pyb_installed(module):
            raise UserError(self.env._("This tool needs the %(label)s module.", label=label))

    @mcp_tool(
        "task_create", title="Create a project task", scopes=("read_write",),
        risk="low", writes=True, crud="create",
        description="Create a task in a project. Returns the task id and its "
                    "change-set, so it previews and undoes like any other write.",
        params=[
            {"name": "name", "type": "string", "required": True},
            {"name": "project", "type": "string", "required": True,
             "description": "Project name (exact or partial match)."},
            {"name": "description", "type": "string"},
            {"name": "assignee", "type": "string",
             "description": "Login or name of the user to assign it to."},
            {"name": "deadline", "type": "string",
             "description": "YYYY-MM-DD."},
            {"name": "partner", "type": "string", "description": "Customer name."},
        ])
    def task_create(self, name, project, description=None, assignee=None,
                    deadline=None, partner=None):
        self._require("project", "Project")
        Task = self.env["project.task"]
        Task.check_access("create")
        project_rec = self.env["project.project"].search(
            [("name", "=", project)], limit=1) or self.env["project.project"].search(
            [("name", "ilike", project)], limit=1)
        if not project_rec:
            raise UserError(self.env._("No project matching %(name)s.", name=project))

        vals = {"name": name, "project_id": project_rec.id}
        if description:
            vals["description"] = description
        if deadline:
            vals["date_deadline"] = deadline
        if assignee:
            user = self._pyb_find_user(assignee)
            vals["user_ids"] = [(6, 0, [user.id])]
        if partner:
            partner_rec = self.env["res.partner"].search([("name", "ilike", partner)], limit=1)
            if not partner_rec:
                raise UserError(self.env._("No customer matching %(name)s.", name=partner))
            vals["partner_id"] = partner_rec.id

        task = Task.create(vals)
        return {"created": task, "result": {
            "task_id": task.id, "name": task.name, "project": project_rec.name,
            "deadline": str(task.date_deadline) if task.date_deadline else None,
        }}

    @mcp_tool(
        "timesheet_log", title="Log a timesheet entry", scopes=("read_write",),
        risk="low", writes=True, crud="create",
        description="Log hours against a task or project for a user.",
        params=[
            {"name": "hours", "type": "number", "required": True},
            {"name": "description", "type": "string", "required": True},
            {"name": "task_id", "type": "integer",
             "description": "Task to log against. Give this or 'project'."},
            {"name": "project", "type": "string",
             "description": "Project name, when there is no specific task."},
            {"name": "date", "type": "string", "description": "YYYY-MM-DD, default today."},
            {"name": "employee", "type": "string",
             "description": "Employee name; defaults to the calling user's own."},
        ])
    def timesheet_log(self, hours, description, task_id=None, project=None,
                      date=None, employee=None):
        self._require("hr_timesheet", "Timesheets")
        Line = self.env["account.analytic.line"]
        Line.check_access("create")
        if hours <= 0:
            raise UserError(self.env._("Hours must be greater than zero."))

        vals = {"name": description, "unit_amount": hours,
                "date": date or fields.Date.context_today(self)}
        if task_id:
            task = self.env["project.task"].browse(task_id).exists()
            if not task:
                raise UserError(self.env._("No task with id %s.", task_id))
            task.check_access("read")
            vals["task_id"] = task.id
            vals["project_id"] = task.project_id.id
        elif project:
            project_rec = self.env["project.project"].search([("name", "ilike", project)], limit=1)
            if not project_rec:
                raise UserError(self.env._("No project matching %(name)s.", name=project))
            vals["project_id"] = project_rec.id
        else:
            raise UserError(self.env._("Give either a task_id or a project."))

        employee_rec = self._pyb_find_employee(employee)
        if employee_rec:
            vals["employee_id"] = employee_rec.id

        line = Line.create(vals)
        return {"created": line, "result": {
            "line_id": line.id, "hours": line.unit_amount,
            "date": str(line.date), "task_id": line.task_id.id or None,
            "employee": line.employee_id.name or None,
        }}

    @mcp_tool(
        "leave_balance", title="Time off balance", risk="low",
        description="Remaining time-off allocation per leave type for an "
                    "employee. Read-only.",
        params=[{"name": "employee", "type": "string",
                 "description": "Employee name; defaults to the calling user's own."}])
    def leave_balance(self, employee=None):
        self._require("hr_holidays", "Time Off")
        employee_rec = self._pyb_find_employee(employee)
        if not employee_rec:
            raise UserError(self.env._(
                "No employee record found%(who)s.",
                who=" for %s" % employee if employee else " for you"))
        employee_rec.check_access("read")

        Allocation = self.env["hr.leave.allocation"]
        Leave = self.env["hr.leave"]
        balances = {}
        for allocation in Allocation.search([
                ("employee_id", "=", employee_rec.id), ("state", "=", "validate")]):
            key = allocation.holiday_status_id.name or "?"
            balances.setdefault(key, {"allocated": 0.0, "taken": 0.0})
            balances[key]["allocated"] += allocation.number_of_days or 0.0
        for leave in Leave.search([
                ("employee_id", "=", employee_rec.id), ("state", "=", "validate")]):
            key = leave.holiday_status_id.name or "?"
            balances.setdefault(key, {"allocated": 0.0, "taken": 0.0})
            balances[key]["taken"] += leave.number_of_days or 0.0

        return {"employee": employee_rec.name, "balances": [
            {"type": key, "allocated": round(value["allocated"], 2),
             "taken": round(value["taken"], 2),
             "remaining": round(value["allocated"] - value["taken"], 2)}
            for key, value in sorted(balances.items())
        ]}

    def _pyb_find_user(self, term):
        user = self.env["res.users"].search(
            ["|", ("login", "=", term), ("name", "=", term)], limit=1)
        if not user:
            user = self.env["res.users"].search([("name", "ilike", term)], limit=1)
        if not user:
            raise UserError(self.env._("No user matching %(name)s.", name=term))
        return user

    def _pyb_find_employee(self, term):
        Employee = self.env["hr.employee"]
        if not term:
            return Employee.search([("user_id", "=", self.env.uid)], limit=1)
        return Employee.search([("name", "ilike", term)], limit=1)
