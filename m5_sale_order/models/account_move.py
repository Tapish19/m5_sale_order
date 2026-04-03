# -*- coding: utf-8 -*-

from odoo import api, models, fields, _


class AccountMove(models.Model):
    _inherit = 'account.move'

    pl = fields.Float(string='Gross Profit', copy=False)
    pl_percentage = fields.Float(string='Margin', copy=False)

    # server action to update historical data of above fields from respective sale order.
    def action_update_pl(self):
        """Update the pl and pl_percentage fields from the sale order."""
        for move in self:
            if move.invoice_origin:
                sale_order = self.env['sale.order'].search([('name', '=', move.invoice_origin)], limit=1)
                if sale_order:
                    move.pl = sale_order.pl
                    move.pl_percentage = sale_order.pl_percentage
                else:
                    move.pl = 0.0
                    move.pl_percentage = 0.0
            else:
                move.pl = 0.0
                move.pl_percentage = 0.0
