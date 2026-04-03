from odoo import models, fields, api, _
from odoo.exceptions import UserError


class SaleOrderInvoiceConfirmWizard(models.TransientModel):
    _name = 'sale.order.invoice.confirm.wizard'
    _description = 'Confirm Invoice Creation Wizard'

    order_id = fields.Many2one('sale.order', string='Order', required=True)

    @api.model
    def default_get(self, fields):
        """Override to fetch the active sale order from the context."""
        res = super(SaleOrderInvoiceConfirmWizard, self).default_get(fields)
        # Fetch the active_id from the context and set it as the order_id
        order_id = self.env.context.get('active_id')
        if order_id:
            res.update({'order_id': order_id})
        return res

    def action_confirm(self):
        """Proceed with the original invoice wizard after confirmation."""
        self.ensure_one()

        # Make sure the sale.order record exists
        if not self.order_id:
            raise UserError(_('The sale order record does not exist or has been deleted.'))

        # Call the original Odoo sale.advance.payment.inv wizard
        action = self.env.ref('sale.action_view_sale_advance_payment_inv').read()[0]

        # Pass the order_id into the context so that the wizard knows which sale order to work with
        action['context'] = {
            'default_order_id': self.order_id.id,
            'active_id': self.order_id.id,  # Ensures the wizard receives the active sale order
            'active_model': 'sale.order',  # Set the active model to sale.order
            'active_ids': [self.order_id.id],
        }
        return action

    def action_update_delivered_quantity(self):
        """Update delivered quantity (qty_delivered) to match the ordered quantity (product_uom_qty),
        but only for lines where they are different or qty_delivered is zero."""
        if self.order_id:
            for line in self.order_id.order_line:
                if line.product_uom_qty > 0 and (line.qty_delivered == 0 or line.qty_delivered != line.product_uom_qty):
                    # Only update delivered quantity if it's zero or doesn't match the ordered quantity
                    line.qty_delivered = line.product_uom_qty

    def action_cancel(self):
        """Cancel and close the wizard."""
        return {'type': 'ir.actions.act_window_close'}
