from odoo import models, fields, api, _


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    def action_view_virtual_tags(self):
        context = self.env.context.copy()
        context['create'] = False
        context['edit'] = False
        context['delete'] = False
        context['import'] = False
        context['export'] = False

        return {
            'name': _('Materials in Processing'),
            'type': 'ir.actions.act_window',
            'res_model': 'blanking.processing.order.line',
            'view_mode': 'tree,form',
            'domain': [
                ('default_code', '=', self.default_code),
                ('processing_order_id.state', '=', 'planned')
            ],
            'views': [(self.env.ref('m13_processing.view_blanking_processing_order_line_list').id, 'tree')],
            'target': 'new',
            'context': context,
        }
