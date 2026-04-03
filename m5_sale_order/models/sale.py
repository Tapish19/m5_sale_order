# -*- coding: utf-8 -*-

import logging
from odoo import api, models, fields, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools.misc import formatLang, get_lang
from odoo.tools import DEFAULT_SERVER_DATETIME_FORMAT, float_compare, float_round
from odoo.addons.sale_stock.models.sale_order import SaleOrderLine as Sale_Order_Line
from odoo.addons.m18_tools.float_util import is_float_value

_logger = logging.getLogger(__name__)


class ButtonStringUpdater(models.TransientModel):
    _name = 'button.string.updater'
    _description = 'Update Button Strings'

    # Dummy field for display purposes
    info = fields.Text(default="Press the button to update 'Validate' buttons to 'Confirm'.")

    # @api.multi
    def update_button_strings(self):
        env = self.env
        view_obj = env['ir.ui.view']
        views = view_obj.search([('arch_db', 'ilike', 'string="Validate"')])
        for view in views:
            new_arch = view.arch_db.replace('string="Validate"', 'string="Confirm"')
            view.write({'arch_db': new_arch})


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    sale_delivery_line_ids = fields.One2many('sale.delivery.line', 'sale_delivery_line_id')
    # smart buttons
    freight_count = fields.Integer(compute='compute_freight_count')
    release_count = fields.Integer(compute='compute_release_count')
    blanking_count = fields.Integer(compute='compute_blanking_count')

    # add new field 'Vendor Purchase Order No'
    vendor_po_no = fields.Char(string="Vendor Purchase Order No.")
    ship_via = fields.Char(string="Ship VIA")
    job_bid = fields.Selection([
        ('job', 'Job'),
        ('bid', 'Bid')
    ], string='Job/Bid')
    follow_up = fields.Selection([
        ('open', 'Open'),
        ('close', 'Close')
    ], string='Follow-up Status')

    ship_date = fields.Datetime(string='Ship Date', index=True,
                                states={'draft': [('readonly', False)], 'sent': [('readonly', False)]}, copy=False)
    promise_date = fields.Datetime(string='Promised Ship Date', index=True,
                                   states={'draft': [('readonly', False)], 'sent': [('readonly', False)]},
                                   copy=False, readonly=True, )
    pl = fields.Float(string='Gross Profit', copy=False, store=True, )
    pl_percentage = fields.Float(string='Margin', copy=False, store=True)
    estimated_gp = fields.Float(string='Est GP', readonly=True)
    estimated_margin = fields.Float(string='Est Margin', readonly=True)
    so_date = fields.Datetime(string='SO Date', index=True, copy=False, readonly=True)
    was_cancelled = fields.Boolean(string="Was Cancelled", default=False)
    processing_status = fields.Selection([
        ('draft', 'Draft'),
        ('planned', 'In Process'),
        ('done', 'Processing Done'),
        ('no', 'Nothing to Process')
    ], string='Processing Status', compute='_get_processing_status', readonly=True)
    bypass_invoice_warning = fields.Boolean(string="Bypass Overdue Invoices", default=False, copy=False)
    invoice_date = fields.Date(
        string='Invoice Date',
        compute='_compute_invoice_date',
        store=True,
        help='Date of the last invoice generated for this sale order.'
    )

    has_mismatched_lines = fields.Boolean(
        string="Has Mismatched Lines",
        compute="_compute_has_mismatched_lines",
        store=False  # No need to store, it's dynamic
    )
    origin1 = fields.Selection(
        [('dfars', 'DFARS'), ("domestic", 'DOMESTIC'), ("no restriction", "No RESTRICTIONS")], string="Origin")

    # Deepak fixed the values in the tree pivot view for group filter
    @api.model
    def read_group(self, domain, fields, groupby, offset=0, limit=None, orderby=False, lazy=True):
        # Work on a copy; don't mutate the original list coming from the client
        fields2 = list(fields)

        # Do we need to output pl_percentage in grouped rows?
        want_margin = any(f.split(':')[0] == 'pl_percentage' for f in fields2)
        want_est = any(f.split(':')[0] == 'estimated_margin' for f in fields2)

        # Helper: is a base measure already requested (with any aggregator)?
        def has_measure(base_name):
            return any(f.split(':')[0] == base_name for f in fields2)

        # Ensure required base sums are present exactly once
        if want_margin:
            if not has_measure('pl'):
                fields2.append('pl:sum')
            if not has_measure('amount_total'):
                fields2.append('amount_total:sum')
            if want_est and not has_measure('estimated_gp'): fields2.append('estimated_gp:sum')

        # Run the actual grouped query
        res = super(SaleOrder, self).read_group(
            domain, fields2, groupby, offset=offset, limit=limit, orderby=orderby, lazy=lazy
        )

        # Post-process: weighted margin = Σ(GP) / Σ(Total)
        if want_margin or want_est:
            for g in res:
                gp = (g.get('pl_sum') if 'pl_sum' in g else g.get('pl', 0.0)) or 0.0
                total = (g.get('amount_total_sum') if 'amount_total_sum' in g else g.get('amount_total', 0.0)) or 0.0
                g['pl_percentage'] = (gp / total) if total else 0.0

                egp = (g.get('estimated_gp_sum') or g.get('estimated_gp') or 0.0)
                g['estimated_margin'] = (egp / total) if total else 0.0

        return res

    # @arpan-----override the _get_invoice_status method to add condtion in qty_delivered
    @api.depends('state', 'order_line.invoice_status')
    def _get_invoice_status(self):
        """
        Compute the invoice status of a SO. Possible statuses:
        - no: if the SO is not in status 'sale' or 'done', we consider that there is nothing to
          invoice. This is also the default value if the conditions of no other status is met.
        - to invoice: if any SO line is 'to invoice', the whole SO is 'to invoice'
        - invoiced: if all SO lines are invoiced, the SO is invoiced.
        - upselling: if all SO lines are invoiced or upselling, the status is upselling.
        """
        unconfirmed_orders = self.filtered(lambda so: so.state not in ['sale', 'done'])
        unconfirmed_orders.invoice_status = 'no'
        confirmed_orders = self - unconfirmed_orders
        if not confirmed_orders:
            return
        line_invoice_status_all = [
            (d['order_id'][0], d['invoice_status'])
            for d in self.env['sale.order.line'].read_group([
                ('order_id', 'in', confirmed_orders.ids),
                ('is_downpayment', '=', False),
                ('display_type', '=', False),
            ],
                ['order_id', 'invoice_status'],
                ['order_id', 'invoice_status'], lazy=False)]
        for order in confirmed_orders:
            line_invoice_status = [d[1] for d in line_invoice_status_all if d[0] == order.id]
            real_lines = order.order_line.filtered(
                lambda l: not l.display_type and not l.is_downpayment)
            if order.state not in ('sale', 'done') or all(l.qty_delivered <= 0 for l in real_lines):
                order.invoice_status = 'no'
                continue
            elif any(invoice_status == 'to invoice' for invoice_status in line_invoice_status):
                order.invoice_status = 'to invoice'
            elif line_invoice_status and all(invoice_status == 'invoiced' for invoice_status in line_invoice_status):
                order.invoice_status = 'invoiced'
            elif line_invoice_status and all(
                    invoice_status in ('invoiced', 'upselling') for invoice_status in line_invoice_status):
                order.invoice_status = 'upselling'
            else:
                order.invoice_status = 'no'

    def open_contract_review(self):
        # The action to open the Contract Review link
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': f'https://contract-review-virid.vercel.app/?so_name={self.name}',
            'target': 'new',
        }

    # access  right for Margin and Gross profit in sale order form .
    @api.model
    def fields_get(self, allfields=None, attributes=None):
        res = super(SaleOrder, self).fields_get(allfields, attributes)
        editable_fields = ['pl_percentage', 'pl']
        user = self.env.user
        if not user.has_group('m5_sale_order.edit_gross_profit_margin_group'):
            for field in editable_fields:
                if field in res:
                    res[field]['readonly'] = True
        return res

    @api.depends('order_line.product_uom_qty', 'order_line.qty_delivered')
    def _compute_has_mismatched_lines(self):
        """Compute whether the sale order has any mismatched quantities, excluding service products."""
        for order in self:
            order.has_mismatched_lines = any(
                line.product_id.type != 'service' and line.product_uom_qty != line.qty_delivered
                for line in order.order_line
            )

    @api.depends('invoice_ids', 'invoice_ids.invoice_date', 'invoice_ids.state', 'invoice_ids.amount_residual',
                 'invoice_status')
    def _compute_invoice_date(self):
        for order in self:
            # Filter invoices that are not canceled, are of type 'out_invoice', and are fully invoiced
            invoices = order.invoice_ids.filtered(
                lambda inv: inv.state != 'cancel' and inv.type == 'out_invoice' and order.invoice_status == 'invoiced'
            )
            if invoices and any(inv.invoice_date for inv in invoices):
                # Get the date of the most recent invoice
                try:
                    order.invoice_date = max(invoices.mapped('invoice_date'))
                except Exception as e:
                    order.invoice_date = False
            else:
                order.invoice_date = False

    @api.depends('state', 'blanking_count')
    def _get_processing_status(self):
        for order in self:
            processing_records = order.env['blanking.processing.order'].search([('sale_order_id', 'in', [order.id])],
                                                                               limit=1)
            if processing_records and processing_records.state == 'draft':
                order.processing_status = 'draft'
            elif processing_records and processing_records.state == 'planned':
                order.processing_status = 'planned'
            elif processing_records and processing_records.state == 'done':
                order.processing_status = 'done'
            else:
                order.processing_status = 'no'

    @api.model
    def create(self, vals):
        # Create the sale order as usual
        # @arpan made changes in create method in order to replace the original log message with customized one
        state = vals.get('state', 'draft')
        sequence_code = 'sale.order.quotations' if state == 'draft' else 'sale.order'

        # Assign sequence to name before creation
        vals['name'] = self.env['ir.sequence'].next_by_code(sequence_code) or _('New')
        record = super(SaleOrder, self.with_context(mail_create_nolog=True)).create(vals)
        # Determine the correct sequence based on the state after creation
        quote_number = record.name
        record.message_post(
            body=_("%s has been created.") % quote_number,
            message_type='notification',
            subtype_id=self.env.ref('mail.mt_note').id
        )
        if record.order_line:
            for sline in record.order_line:
                sline._set_sequence()
        return record

    def action_cancel(self):
        # Set the flag to true when a confirmed sales order is cancelled
        if self.state == 'sale':
            self.write({'was_cancelled': True})
        return super(SaleOrder, self).action_cancel()

    def update_crm_stage_to_won(self):
        """Update the linked CRM lead's stage to a stage where `is_won` is True."""
        for order in self:
            crm_lead = self.env['crm.lead'].search([('order_ids', '=', order.id)], limit=1)
            if crm_lead:
                won_stage = self.env['crm.stage'].search([('is_won', '=', True)], limit=1)
                if won_stage:
                    crm_lead.stage_id = won_stage.id

    def write(self, vals):
        # Call the original write method
        result = super(SaleOrder, self).write(vals)
        # If the state changes and is 'sale', update the CRM lead's stage
        if 'state' in vals and vals['state'] == 'sale':
            self.update_crm_stage_to_won()
        if self.order_line:
            for sline in self.order_line:
                sline._set_sequence()
        return result

    def _compute_pl(self):

        venture = self.env['res.partner'].search([('name', '=', 'Venture Metals')], limit=1)
        FreightOrder = self.env['freight.order']
        for order in self:
            if order.partner_id == venture:
                # 100% gross profit = revenue
                order.pl = order.amount_untaxed
                order.pl_percentage = 1.0
            else:
                pickings = order.picking_ids
                done_pickings = pickings.filtered(lambda p: p.state == 'done')
                pending_pickings = pickings.filtered(lambda p: p.state in ('waiting', 'confirmed', 'draft'))

                if done_pickings:
                    # Sum the total_value of pickings that are in 'done' state
                    total_value = sum(abs(picking.total_value) for picking in done_pickings)
                    freight_orders = FreightOrder.search([
                        ('sale_ids', 'in', order.id),
                        ('state', '=', 'delivered'),
                    ])

                    # pick correct cost field
                    freight_cost = sum(f.amount_total for f in freight_orders)
                    order.pl = order.amount_untaxed - total_value - freight_cost
                    if order.amount_untaxed != 0 and order.pl is not None and order.pl != 0:
                        order.pl_percentage = (order.pl / order.amount_untaxed)
                    else:
                        order.pl_percentage = None
                else:
                    # Reset values if no done pickings
                    order.pl = None
                    order.pl_percentage = None




    # define compute_blanking_count for blanking.processing.order map with sale_order_id
    def compute_blanking_count(self):
        for record in self:
            model_records = self.env['ir.model'].search([
                ('model', '=', 'blanking.processing.order')
            ], limit=1)
            if model_records:
                record.blanking_count = self.env['blanking.processing.order'].search_count(
                    [('sale_order_id', 'in', [record.id])])
            else:
                record.blanking_count = 0

    def get_blank(self):
        """ return tree view for blanking.processing.order"""
        model_records = self.env['ir.model'].search([
            ('model', '=', 'blanking.processing.order')
        ], limit=1)
        if model_records:
            return {
                'type': 'ir.actions.act_window',
                'name': 'Processing',
                'view_mode': 'tree,form',
                'res_model': 'blanking.processing.order',
                'domain': [('sale_order_id', 'in', [self.id])],
                'context': "{'create': True}"
            }
        else:
            return {}

    def compute_release_count(self):
        for record in self:
            model_records = self.env['ir.model'].search([
                ('model', '=', 'release.document')
            ], limit=1)
            if model_records:
                record.release_count = self.env['release.document'].search_count([('origin', '=', record.name)])
            else:
                record.release_count = 0

    def compute_freight_count(self):
        for record in self:
            model_records = self.env['ir.model'].search([
                ('model', '=', 'freight.order')
            ], limit=1)
            if model_records:
                record.freight_count = self.env['freight.order'].search_count(
                    [('origin', '=', record.name)])
            else:
                record.freight_count = 0

    def get_freight(self):
        """ return tree view for freight"""
        model_records = self.env['ir.model'].search([
            ('model', '=', 'freight.order')
        ], limit=1)
        if model_records:
            return {
                'type': 'ir.actions.act_window',
                'name': 'Freight',
                'view_mode': 'tree,form',
                'res_model': 'freight.order',
                'domain': [('origin', '=', self.name)],
                'context': "{'create': True}"
            }
        else:
            return {}

    def get_release(self):
        """ return tree view for Release"""
        model_records = self.env['ir.model'].search([
            ('model', '=', 'release.document')
        ], limit=1)
        if model_records:
            return {
                'type': 'ir.actions.act_window',
                'name': 'Release',
                'view_mode': 'tree,form',
                'res_model': 'release.document',
                'domain': [('origin', '=', self.name)],
                'context': "{'create': True}"
            }
        else:
            return {}

    def _prepare_invoice(self):
        invoice_vals = super(SaleOrder, self)._prepare_invoice()
        invoice_vals['ref'] = self.vendor_po_no or ''
        # Set pl and pl_percentage from sale to invoice
        invoice_vals['pl'] = self.pl if self.pl else 0.00
        invoice_vals['pl_percentage'] = self.pl_percentage if self.pl_percentage else 0.00
        return invoice_vals

    @api.onchange('partner_id')
    def onchange_partner_id(self):
        res = super(SaleOrder, self).onchange_partner_id()
        if self.partner_id:
            self.ship_via = self.partner_id.ship_via or ''
        return res

    def _find_mail_template(self, force_custom_template_id=False):
        """
        Override to select a custom template if necessary
        """
        if force_custom_template_id:
            return force_custom_template_id
        return super(SaleOrder, self)._find_mail_template()

    def action_quotation_send(self):
        '''
        Overrides the default function to send the quote by email.
        Loads the EOXS template by default if set, and updates the order sequence when the quotation is sent.
        '''
        # Get the custom template ID if it exists, or default to the template found by the base method
        custom_template_id = self.env.ref('m5_sale_order.mail_template_sale_eoxs', False)
        template_id = self._find_mail_template(
            force_custom_template_id=custom_template_id.id if custom_template_id else False)

        # Call the super method and get its action dictionary
        action = super(SaleOrder, self).action_quotation_send()
        # Update the context with the EOXS template ID
        action['context'].update({
            'default_template_id': template_id,
            'default_use_template': bool(template_id),
            'default_email_from': self.user_id.partner_id.email if self.user_id.partner_id.email else '',
        })
        return action

    @api.returns('mail.message', lambda value: value.id)
    def message_post(self, **kwargs):
        if kwargs.get('message_type') == 'comment' and not kwargs.get('subject'):
            for order in self:
                customer_name = order.partner_id.name if order.partner_id else ''
                kwargs['subject'] = f"Re:{order.name} - {customer_name}"
        return super(SaleOrder, self).message_post(**kwargs)


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    # @nav --- Sync UoM Between Quantity and Unit Price in purchase order Line
    @api.onchange('product_uom')
    def onchange_product_uom(self):
        if self.product_uom:
            self.price_uom = self.product_uom.id

    @api.model
    def _add_product_uom_domain(self):
        return [('category_id', 'in',
                 [self.env.ref('uom.product_uom_categ_kgm').id, self.env.ref('uom.uom_categ_length').id,
                  self.env.ref('m10_master.uom_categ_each').id])]

    @api.model
    def _default_uom(self):
        """Set default UOM to custom 'Each' based on its XML ID."""
        uom_each_id = self.env.ref('m10_master.uom_unit_each1', raise_if_not_found=False)
        if uom_each_id:
            return uom_each_id.id
        return False

    # add new fields gauge_product_template_id as related field to add domain on gauge_id
    product_uom_qty = fields.Float(string='Quantity', digits=[16, 4], required=True, default=1.0)
    price_unit = fields.Float('Unit Price', required=True, digits=[16, 8], default=0.0)

    gauge_product_template_id = fields.Many2one(string="Product Template", related='product_id.product_tmpl_id',
                                                store=True)
    gauge_id = fields.Many2one('steel.gauge', string='Gauge')
    gauge_median = fields.Float(string="Median", digits=[16, 4])
    thickness_min = fields.Float(string="Thickness(min)", digits=[16, 4])
    thickness_max = fields.Float(string="Thickness(max)", digits=[16, 4])

    width_min = fields.Float(string="Width(min)", digits=[16, 4])
    width_max = fields.Float(string="Width(max)", digits=[16, 4])
    length_min_hide = fields.Boolean(compute='_compute_length_min_hide', store=True)
    dimension_1 = fields.Float(string="Dimension 1", digits=[16, 4])
    dimension_2 = fields.Float(string="Dimension 2", digits=[16, 4])
    # add new fields Length 3
    length_3_min = fields.Float(string="Length 3 Min", digits=[16, 4], help="Value in Foot")
    length_3_max = fields.Float(string="Length 3 Max", digits=[16, 4], help="Value in Inches")

    hide_angle_type_product = fields.Boolean(compute='_compute_hide_angle_type_product', store=True)
    hide_bar_type_product = fields.Boolean(compute='_compute_hide_bar_type_product', store=True)
    hide_flat_square_bar_type_product = fields.Boolean(compute='_compute_hide_flat_square_bar_type_product', store=True)
    hide_square_type_product = fields.Boolean(compute='_compute_hide_square_type_product', store=True)
    hide_rectangular_tube_type_product = fields.Boolean(compute='_compute_hide_rectangular_tube_type_product',
                                                        store=True)
    length_min = fields.Float(string="Length(min)", digits=[16, 4])
    length_max = fields.Float(string="Length(max)", digits=[16, 4])
    hide_sheet_type_product = fields.Boolean(compute='_compute_hide_sheet_type_product', store=True)
    # add new field for Bar Grating type product variant hide
    hide_bar_grating_type_product = fields.Boolean(compute='_compute_hide_bar_grating_type_product', store=True)
    number_of_coil = fields.Integer(string="No. of Pcs")
    number_of_coil_delivered = fields.Integer(string="Pcs Delivered", compute="compute_number_of_coil_delivered",
                                              store=True)
    number_of_coil_invoiced = fields.Integer(string="Pcs Invoice", compute="compute_number_of_coil_invoiced")
    # add new field Weight/ft
    weight_per_ft = fields.Float(string="Weight/Ft", digits=[16, 4])
    weight_per_sqft = fields.Float(string="Weight/Sqft", digits=[16, 4])
    sq_ft_piece = fields.Float(string="Sqft/piece", digits=[16, 4])
    weight_per_sheet = fields.Float(string="Weight/Piece", digits=[16, 4], readonly=True)
    weight_calculated = fields.Float(string="Weight", digits=[16, 4], readonly=True)
    # add new field for Total Footage
    total_footage = fields.Float(string="Total Footage", digits=[16, 4], readonly=True)
    total_inches = fields.Float(string="Total Inches", digits=[16, 4], readonly=True, compute='_compute_total_inches',
                                store=True)
    coating_weight_id = fields.Many2one('coating.weight', string='Coating Weight')
    grade_id = fields.Many2one('res.grade', string='Grade')
    # Add a field named Finish as Char
    finish = fields.Char(string="Finish")
    id_min = fields.Float(string="ID(min)")
    id_max = fields.Float(string="ID(max)")
    od_min = fields.Float(string="OD(min)")
    od_max = fields.Float(string="OD(max)")
    oil_dry_id = fields.Many2one('res.oil.dry', string='Oil/Dry')
    nct_ct_id = fields.Many2one('res.nct.ct', string='NCT/CT')
    piw = fields.Integer(string='PIW', compute='_compute_piw', store=True)
    comment = fields.Text(string='Comment')
    product_uom = fields.Many2one('uom.uom', string='Unit of Measure', domain=_add_product_uom_domain,
                                  default=lambda self: self._default_uom())
    product_uom_category_id = fields.Many2one(related='product_uom.category_id')
    price_uom = fields.Many2one('uom.uom', domain="[('category_id', '=', product_uom_category_id)]",
                                default=lambda self: self.env['uom.uom'].search([('name', '=', 'Each')], limit=1))
    # Calculation related to Sub Total
    price_per_piece = fields.Float(string="Price/Piece", digits=[16, 8], readonly=True)
    price_per_ft = fields.Float(string="Price/Ft", digits=[16, 8], readonly=True)
    price_per_lb = fields.Float(string="Price/Lb", digits=[16, 8], readonly=True)
    # Chemical properties fields
    c = fields.Float(string="C", digits=[16, 2])
    mn = fields.Float(string="Mn", digits=[16, 2])
    p = fields.Float(string="P", digits=[16, 2])
    ni = fields.Float(string="S", digits=[16, 2])
    al = fields.Float(string="Al", digits=[16, 2])
    foot_to_pound = fields.Float(string="Foot to Pound", digits=[16, 4], compute='_compute_foot_to_pound', store=True)

    id_measurement = fields.Float(string="ID")
    max_weight = fields.Float(string="Max Weight(Lbs)")
    is_coil_product = fields.Boolean(string="Is Coil Product", compute="compute_is_coil_product")

    default_code = fields.Char(string="Item Code", related="product_id.default_code")
    product_type_default = fields.Selection(related="product_id.product_type")
    # add new field cute type as selection type will me rectangle,circle,rings
    cut_type = fields.Selection(
        [('rectangle', 'Rectangle'), ("circle", "Circle"), ("ring", "Ring"),
         ('dwg_rectangle', 'DWG'), ('coil_rectangle', 'Coil')], string="Shape",
        default='rectangle')
    cut_length = fields.Float(string="Length", digits=[16, 3])
    cut_width = fields.Float(string="Width", digits=[16, 3])
    cut_diameter = fields.Float(string="Diameter", digits=[16, 3])
    cut_inner_diameter = fields.Float(string="Inner Diameter", digits=[16, 3])
    cut_outer_diameter = fields.Float(string="Outer Diameter", digits=[16, 3])
    calculate_weight = fields.Float(string="Weight", digits=[16, 4])
    calculate_no_of_piece = fields.Float(string="No of Pieces")
    # add new field long_length as float
    long_length = fields.Float(string="Length", digits=[16, 3])
    gross_profit_margin = fields.Float(string="GM(%)", compute='_compute_gross_profit_margin', store=True)
    cogs = fields.Float(string="COGS", compute='_compute_cogs_from_unused_lots')

    # add new field Billing Weight
    billing_weight = fields.Float(string="Billing Weight", digits=[16, 4], readonly=True,
                                  compute='_compute_billing_weight', store=True)
    misc_billing_weight = fields.Float(string="Misc Billing Weight", digits=[16, 4])

    # add new field  related_product_type
    related_product_type = fields.Selection(related='product_id.type', store=True, readonly=True)

    delivery_status = fields.Char(string='Delivery Status', compute='_compute_delivery_status', store=True)
    order_id = fields.Many2one('sale.order', string='Order Reference', required=False, ondelete='cascade', index=True,
                               copy=False)

    vendor_id = fields.Many2one('res.partner', string='Vendor')
    custom_sequence = fields.Integer(string='Sequence', copy=False,
                                     help="The sequence number defaults to zero and updates automatically after saving")
    # Add a new field Cutting Method as selection with option- (Plasma Burn to Size,Plasma Burn to Finish,Waterjet, Does not apply)
    cutting_method = fields.Selection([
        ('plasma_burn_to_size', 'Plasma Burn to Size'),
        ('plasma_burn_to_finish', 'Plasma Burn to Finish'),
        ('waterjet', 'Waterjet'),
        ('saw_cut', 'Saw Cut'),
        ('does_not_apply', 'Does not apply')
    ], string="Cutting Method")
    additional_description = fields.Text(string='Additional Description')
    customer_part_number = fields.Char(string='Customer Part #')
    # @arpan added new field and compute method on 06/05/2025
    long_length_foot = fields.Float(string="Length(foot)", digits=[16, 3])
    new_price_subtotal = fields.Float(string="Length(foot)", digits=[16, 8])
    qty_delivered = fields.Float('Delivered Quantity', copy=False, compute='_compute_qty_delivered',
                                 inverse='_inverse_qty_delivered', compute_sudo=True, store=True, digits=[16, 4],
                                 default=0.0)
    # Added new field buyout_stock_type
    buyout_stock_type = fields.Selection([
        ('stock', 'Stock'),
        ('buyout', 'Buyout')
    ], string="Buyout/Stock Type")

    @api.onchange('qty_delivered')
    def _inverse_qty_delivered(self):
        """ When writing on qty_delivered, if the value should be modify manually (`qty_delivered_method` = 'manual' only),
            then we put the value in `qty_delivered_manual`. Otherwise, `qty_delivered_manual` should be False since the
            delivered qty is automatically compute by other mecanisms.
        """
        for line in self:
            if line.qty_delivered_method == 'manual':
                line.qty_delivered_manual = line.qty_delivered
            else:
                line.qty_delivered_manual = 0.0

    # harneet
    @api.onchange('long_length_foot')
    def onchange_long_length_foot(self):
        for rec in self:
            if rec.long_length_foot:
                rec.long_length = rec.long_length_foot * 12

        # harneet

    # Rahul - https://teams.eoxs.com/web#id=4601&action=163&active_id=75&model=project.task&view_type=form&cids=1&menu_id=118
    # Auto-update product_uom_qty when product_uom, number_of_coil, or related fields change
    @api.onchange('product_uom', 'number_of_coil', 'weight_calculated', 'long_length_foot')
    def _onchange_footage_to_qty(self):
        # ORIGINAL CODE – untouched
        foot_uom = self.env['uom.uom'].search([('name', '=', 'foot(ft)')], limit=1)
        for line in self:
            if line.product_uom == foot_uom:
                line.product_uom_qty = line.total_footage or 0.0

            # If no UoM set yet, you can also auto-set one based on logic:
            if not line.product_uom and line.total_footage:
                # Example: if long product → set to foot(ft)
                line.product_uom = foot_uom.id

            # EXTRA LOGIC – runs for other UoMs but doesn’t break the original
            if not line.product_uom or not line.product_uom.name:
                continue

            uom = line.product_uom.name.strip().lower()
            lbs = line.weight_calculated or 0.0

            if uom == 'each':
                line.product_uom_qty = line.number_of_coil or 0.0
            elif uom == 'lbs':
                line.product_uom_qty = lbs
            elif uom in ('inches', 'inch'):
                line.product_uom_qty = getattr(line, 'total_inches', 0.0)
            elif uom in ('cm', 'centimeter', 'centimeters'):
                line.product_uom_qty = getattr(line, 'total_inches', 0.0) * 2.54
            elif uom in ('g', 'gram', 'grams'):
                line.product_uom_qty = lbs * 453.592
            elif uom in ('kg', 'kilogram', 'kilograms'):
                line.product_uom_qty = lbs / 2.20462
            elif uom in ('km', 'kilometer', 'kilometers'):
                line.product_uom_qty = (line.total_footage / 3.28084) / 1000
            elif uom in ('m', 'meter', 'meters'):
                line.product_uom_qty = line.total_footage / 3.28084
            elif uom in ('cwt', 'hundredweight'):
                line.product_uom_qty = lbs / 100.0
            elif uom in ('st', 'short ton', 'short tons'):
                line.product_uom_qty = lbs / 2000.0
            elif uom in ('t', 'ton', 'tons'):
                line.product_uom_qty = lbs / 2204.62
            elif uom in ('cft', 'cubic foot', 'ft³'):
                line.product_uom_qty = line.total_footage or 0.0

            # Keep subtotal the same if quantity changes
            if line.product_uom_qty and line.new_price_subtotal:
                line.price_unit = line.new_price_subtotal / line.product_uom_qty

    @api.model
    def create(self, vals):
        res = super(SaleOrderLine, self).create(vals)
        if res:
            res._set_sequence()
        return res

    def _set_sequence(self):
        for order in self.mapped('order_id'):
            sequence = 1
            for line in order.order_line.sorted(key=lambda l: l.sequence):
                if line.display_type not in ['line_section', 'line_note']:
                    line.with_context(bypass_sequence_update=True).custom_sequence = sequence
                    sequence += 1

    def unlink(self):
        order = self.mapped('order_id')
        res = super(SaleOrderLine, self).unlink()
        if order:
            order.order_line._set_sequence()  # Ensure sequence is reset after deletion
        return res

    def name_get(self):
        result = []
        for so_line in self.sudo():
            name = '%s - %s' % (
                so_line.order_id.name, so_line.name and so_line.name.split('\n')[0] or so_line.product_id.name)
            if so_line.order_partner_id.ref and so_line.custom_sequence:
                name = "%s - %s Pcs- %s" % (so_line.custom_sequence, name, str(so_line.number_of_coil))
            result.append((so_line.id, name))
        return result

    @api.onchange('product_id')
    def _onchange_product_id_vendor(self):
        if self.product_id:
            vendor_ids = self.product_id.variant_seller_ids.mapped('name').ids
            return {'domain': {'vendor_id': [('id', 'in', vendor_ids)]}}
        else:
            return {'domain': {'vendor_id': []}}

    @api.depends('product_id')
    def _compute_cogs_from_unused_lots(self):
        for line in self:
            final_cogs = 0.0
            cogs_value = 0.0
            cogs_quantity = 0.0
            # Get all quants for the product that are not linked to any picking (hence, unused)
            quants = self.env['stock.quant'].search([
                ('product_id', '=', line.product_id.id),
                ('location_id.usage', '=', 'internal'),  # Adjust the usage as per your company's configuration
                ('lot_id', '!=', False),  # Ensures that the quant is linked to a lot
                ('quantity', '>', 0)  # Only consider quants that actually have stock
            ])

            # Sum up COGS from each quant's lot
            for quant in quants:
                # You may need a custom field on the lot or a related field through the product, or calculate it on the fly
                cogs_value += quant.value  # Assuming 'cogs_value' exists on the lot
                cogs_quantity += quant.quantity
            if cogs_value and cogs_quantity:
                # use try except block to avoid divide by zero error
                try:
                    final_cogs = cogs_value / cogs_quantity
                except ZeroDivisionError:
                    final_cogs = 0.0
            line.cogs = final_cogs

    @api.depends('qty_delivered', 'qty_delivered_manual', 'qty_to_invoice', 'order_id.picking_ids.state')
    def _compute_delivery_status(self):
        for line in self:
            pickings = line.order_id.picking_ids
            # Filter out the pickings that are done and related to this product
            related_pickings = pickings.filtered(lambda p: p.state == 'done' and any(
                move.product_id == line.product_id and move.state == 'done' for move in p.move_lines))
            if related_pickings:
                line.delivery_status = 'Delivered'
            else:
                line.delivery_status = 'Not Delivered'

    def open_lot_seiral_details(self):
        context = self.env.context.copy()  # Duplicate the context to avoid side-effects
        # context['default_order_id'] = self.order_id.id if self.order_id else False
        context['create'] = False
        context['edit'] = False
        context['delete'] = False
        context['import'] = False
        context['export'] = False

        return {
            'name': _('Control Tag#'),  # The window title
            'res_model': 'stock.production.lot',
            'domain': [('default_code', '=', self.default_code), ('number_of_pcs', '>', 0)],
            'type': 'ir.actions.act_window',
            'views': [(self.env.ref('m6_lot_serial_number.view_stock_production_lot_list_inherited').id, 'tree')],
            'target': 'new',
            'context': context,
        }

    @api.depends('cut_length', 'cut_width', 'product_id', 'cut_diameter', 'cut_outer_diameter',
                 'cut_type', 'number_of_coil', 'misc_billing_weight')
    def _compute_billing_weight(self):
        for rec in self:
            if rec.product_id.product_type == 'long':
                rec.billing_weight = rec.weight_calculated
            elif rec.product_id.product_type == 'short':
                if rec.cut_type == 'rectangle':
                    try:
                        rec.billing_weight = round(((rec.cut_length / 12) * (
                                rec.cut_width / 12) * rec.weight_per_sqft), 4) * rec.number_of_coil
                    except ZeroDivisionError:
                        rec.billing_weight = 0
                elif rec.cut_type == 'circle':
                    try:
                        rec.billing_weight = round(((rec.cut_diameter / 12) * (
                                rec.cut_diameter / 12) * rec.weight_per_sqft), 4) * rec.number_of_coil
                    except ZeroDivisionError:
                        rec.billing_weight = 0
                elif rec.cut_type == 'ring':
                    try:
                        rec.billing_weight = round((
                                (rec.cut_outer_diameter / 12) * (
                                rec.cut_outer_diameter / 12) * rec.weight_per_sqft), 4) * rec.number_of_coil
                    except ZeroDivisionError:
                        rec.billing_weight = 0
                elif rec.cut_type == 'dwg_rectangle':
                    try:
                        rec.billing_weight = round(((rec.cut_length / 12) * (
                                rec.cut_width / 12) * rec.weight_per_sqft), 4) * rec.number_of_coil
                    except ZeroDivisionError:
                        rec.billing_weight = 0
                elif rec.cut_type == 'coil_rectangle':
                    try:
                        rec.billing_weight = round(((rec.cut_width / 12) * rec.weight_per_sqft), 4) * rec.number_of_coil
                    except ZeroDivisionError:
                        rec.billing_weight = 0
                else:
                    rec.billing_weight = 0
            elif rec.product_id.product_type == 'misc':
                rec.billing_weight = rec.misc_billing_weight
            else:
                rec.billing_weight = 0

    #  calculate weight/piece with length and width and weight per sqft with onchange method
    @api.onchange('cut_length', 'cut_width', 'product_id', 'cut_diameter', 'cut_inner_diameter', 'cut_outer_diameter',
                  'cut_type', 'long_length', 'weight_per_ft')
    def onchange_calculate_weight_per_sheet(self):
        for rec in self:
            if rec.product_id.product_type == 'long':
                rec.weight_per_sheet = ((rec.long_length / 12) * rec.weight_per_ft)
            else:
                if rec.cut_type == 'rectangle':
                    try:
                        rec.weight_per_sheet = ((rec.cut_length / 12) * (rec.cut_width / 12) * rec.weight_per_sqft)
                    except ZeroDivisionError:
                        rec.weight_per_sheet = 0
                elif rec.cut_type == 'circle':
                    try:
                        # calulte circle are and multiply with weight per sqft
                        rec.weight_per_sheet = (
                                (3.14 * (rec.cut_diameter / 24) * (rec.cut_diameter / 24)) * rec.weight_per_sqft)
                    except ZeroDivisionError:
                        rec.weight_per_sheet = 0
                elif rec.cut_type == 'ring':
                    try:
                        # calculate ring area and multiply with weight per sqft
                        rec.weight_per_sheet = (
                                ((3.14 * (rec.cut_outer_diameter / 24) * (rec.cut_outer_diameter / 24)) - (
                                        3.14 * (rec.cut_inner_diameter / 24) * (
                                        rec.cut_inner_diameter / 24))) * rec.weight_per_sqft)
                    except ZeroDivisionError:
                        rec.weight_per_sheet = 0
                elif rec.cut_type == 'dwg_rectangle':
                    try:
                        rec.weight_per_sheet = ((rec.cut_length / 12) * (rec.cut_width / 12) * rec.weight_per_sqft)
                    except ZeroDivisionError:
                        rec.weight_per_sheet = 0
                elif rec.cut_type == 'coil_rectangle':
                    try:
                        rec.weight_per_sheet = ((rec.cut_width / 12) * rec.weight_per_sqft)
                    except ZeroDivisionError:
                        rec.weight_per_sheet = 0

    @api.depends('product_id.standard_price', 'product_uom_qty', 'price_unit', 'new_price_subtotal',
                 'weight_calculated')
    def _compute_gross_profit_margin(self):
        for line in self:
            try:
                if line.price_per_lb > 0 and line.product_id.standard_price > 0:
                    line.gross_profit_margin = ((line.new_price_subtotal - (
                            line.weight_calculated * line.product_id.standard_price)) / line.new_price_subtotal) * 100
                else:
                    line.gross_profit_margin = 0
            except ZeroDivisionError:
                line.gross_profit_margin = 0

    @api.onchange('product_uom', 'product_uom_qty')
    def product_uom_change(self):
        if not self.product_uom or not self.product_id:
            self.price_unit = 0.0
            return
        if self.order_id.pricelist_id and self.order_id.partner_id:
            product = self.product_id.with_context(
                lang=self.order_id.partner_id.lang,
                partner=self.order_id.partner_id,
                quantity=self.product_uom_qty,
                date=self.order_id.date_order,
                pricelist=self.order_id.pricelist_id.id,
                uom=self.product_uom.id,
                fiscal_position=self.env.context.get('fiscal_position')
            )
            # self.price_unit = self.env['account.tax']._fix_tax_included_price_company(self._get_display_price(product), product.taxes_id, self.tax_id,
            #                                                                           self.company_id)
        # for line in self:
        #     if line and line.product_uom.name == 'lbs' and line.product_type_default == 'long':
        #         line.product_uom_qty = line.weight_calculated
        #     elif line and line.product_uom.name == 'lbs' and line.product_type_default == 'short':
        #         if line.cut_type and line.cut_type != 'coil_rectangle':
        #             line.product_uom_qty = line.billing_weight

    @api.onchange('calculate_weight')
    def onchange_calculate_weight_pieces(self):
        # hangle divide by zero error and in case of coil type variant show custom error message
        try:
            if self.product_id:
                if not self.product_id.product_template_attribute_value_ids.filtered(
                        lambda x: x.attribute_id.name == 'SHAPE' and x.product_attribute_value_id.name == 'COIL'):
                    if self.calculate_weight and self.weight_per_sheet:
                        try:
                            self.calculate_no_of_piece = self.calculate_weight / self.weight_per_sheet
                        except ZeroDivisionError:
                            raise UserError(_('Please set Weight/Piece for this product!'))
                    else:
                        self.calculate_no_of_piece = 0
                else:
                    raise UserError(
                        _("This product is of the coil type, and we don't calculate number of pieces for such items."))
        except ZeroDivisionError:
            raise UserError(_('Please set Weight/Piece for this product!'))

    @api.onchange('id_measurement')
    def onchange_id_measurement(self):
        id_measure = self.id_measurement
        if id_measure:
            if 'ID -' in self.name:
                id_split = self.name.split('\n')
                if len(id_split) > 1:
                    for el in range(len(id_split)):
                        if 'ID - ' in id_split[el]:
                            id_split[el] = 'ID - ' + str(id_measure)
                            self.name = "\n".join(id_split)
            else:
                self.name += ("\nID - " + str(self.id_measurement))

    @api.onchange('max_weight')
    def onchange_max_weight(self):
        maximum_weight = self.max_weight
        if maximum_weight:
            if 'Max wt - ' in self.name:
                max_split = self.name.split('\n')
                if len(max_split) > 1:
                    for el in range(len(max_split)):
                        if 'Max wt - ' in max_split[el]:
                            max_split[el] = 'Max wt - ' + str(maximum_weight)
                            self.name = "\n".join(max_split)
            else:
                self.name += ("\nMax wt - " + str(self.max_weight))

    @api.depends('is_coil_product', 'product_id')
    def compute_is_coil_product(self):
        if self.product_id:
            product_attribute_values = self.product_id.product_template_attribute_value_ids.mapped('name')
            if 'COIL' in product_attribute_values:
                self.is_coil_product = True
            else:
                self.is_coil_product = False
        else:
            self.is_coil_product = False

    # @api.depends('number_of_coil_delivered')
    # def compute_number_of_coil_delivered(self):
    #     move_pcs_returned = 0
    #     for line in self:
    #         line_move_ids = line.move_ids
    #         if line_move_ids:
    #             move_line_ids = line_move_ids.filtered(lambda x: x.state == 'done')
    #             # move_line_pcs_delivered = move_line_ids.filtered(lambda rec: not rec.picking_id.is_return_picking).mapped('move_line_ids.number_of_pcs')
    #             move_line_pcs_delivered = move_line_ids.filtered(lambda rec: not rec.origin_returned_move_id).mapped(
    #                 'move_line_ids.number_of_pcs')
    #             if move_line_ids.returned_move_ids:
    #                 move_line_pcs_returned = move_line_ids.returned_move_ids.mapped('move_line_ids.number_of_pcs')
    #                 move_pcs_returned = sum(move_line_pcs_returned)
    #             line.number_of_coil_delivered = sum(move_line_pcs_delivered) - move_pcs_returned
    #         else:
    #             line.number_of_coil_delivered = 0

    @api.depends('move_ids.state')
    def compute_number_of_coil_delivered(self):
        for line in self:
            total = 0.0
            done_moves = line.move_ids.filtered(lambda m: m.state == 'done')
            if done_moves:
                pcs = set()
                for move in done_moves:
                    if move.number_of_pcs:
                        pcs.add(move.number_of_pcs)
                    elif move.move_line_ids and 'number_of_pcs' in move.move_line_ids._fields:
                        pcs.update(move.move_line_ids.mapped('number_of_pcs'))
                total = sum(pcs)
            line.number_of_coil_delivered = total

    @api.depends('number_of_coil_invoiced')
    def compute_number_of_coil_invoiced(self):
        for line in self:
            qty_invoiced = line.qty_invoiced
            if line.qty_invoiced and line.number_of_coil:
                piece_per_qty = line.product_uom_qty / line.number_of_coil
                pieces_invoiced = qty_invoiced / piece_per_qty
                pieces_invoiced_round = round(pieces_invoiced)
                line.number_of_coil_invoiced = int(pieces_invoiced_round)
            else:
                line.number_of_coil_invoiced = 0

    @api.depends('product_id', 'number_of_coil', 'long_length')
    def _compute_total_inches(self):
        for line in self:
            if line.product_id:
                if line.number_of_coil:
                    line.total_inches = line.number_of_coil * line.long_length
                else:
                    line.total_inches = line.long_length
            else:
                line.total_inches = 0

    @api.depends('product_id')
    def _compute_hide_bar_grating_type_product(self):
        hide_bar_grating_type_product = False
        for line in self:
            for attribute_line in line.product_id.product_template_attribute_value_ids:
                if attribute_line.product_attribute_value_id.name == 'GRATING':
                    hide_bar_grating_type_product = True
            line.hide_bar_grating_type_product = hide_bar_grating_type_product

    @api.depends('product_id')
    def _compute_hide_bar_type_product(self):
        hide_bar_type_product = False
        for line in self:
            for attribute_line in line.product_id.product_template_attribute_value_ids:
                if attribute_line.product_attribute_value_id.name == 'ROUND BAR' or attribute_line.product_attribute_value_id.name == 'HEX' or attribute_line.product_attribute_value_id.name == 'PIPE':
                    hide_bar_type_product = True
            line.hide_bar_type_product = hide_bar_type_product

    @api.depends('product_id')
    def _compute_hide_flat_square_bar_type_product(self):
        hide_flat_square_bar_type_product = False
        for line in self:
            for attribute_line in line.product_id.product_template_attribute_value_ids:
                if (attribute_line.product_attribute_value_id.name == 'FLAT') or (
                        attribute_line.product_attribute_value_id.name == 'SQUARE BAR') or (
                        attribute_line.product_attribute_value_id.name == 'CHANNEL') or (
                        attribute_line.product_attribute_value_id.name == 'STRIP'):
                    hide_flat_square_bar_type_product = True
            line.hide_flat_square_bar_type_product = hide_flat_square_bar_type_product

    @api.depends('product_id')
    def _compute_hide_square_type_product(self):
        hide_square_type_product = False
        for line in self:
            for attribute_line in line.product_id.product_template_attribute_value_ids:
                if (attribute_line.product_attribute_value_id.name == 'SQUARE TUBE') or (
                        attribute_line.product_attribute_value_id.name == 'ROUND TUBE') or (
                        attribute_line.product_attribute_value_id.name == 'PIPE') or (
                        attribute_line.product_attribute_value_id.name == 'J FLANGE') or (
                        attribute_line.product_attribute_value_id.name == 'H FLANGE'):
                    hide_square_type_product = True
            line.hide_square_type_product = hide_square_type_product

    @api.depends('product_id')
    def _compute_hide_rectangular_tube_type_product(self):
        hide_rectangular_tube_type_product = False
        for line in self:
            for attribute_line in line.product_id.product_template_attribute_value_ids:
                if attribute_line.product_attribute_value_id.name == 'RECTANGULAR TUBE':
                    hide_rectangular_tube_type_product = True
            line.hide_rectangular_tube_type_product = hide_rectangular_tube_type_product

    @api.depends('gauge_median', 'dimension_1', 'dimension_2', 'grade_id')
    def _compute_weight_per_ft(self):
        total_weight_per_ft = 0.00
        for record in self:
            if record.gauge_median and record.dimension_1 and record.dimension_2 and record.product_id:
                for line_sq in record.product_id.product_weight_sqft_ids:
                    if float_round(line_sq.thickness, precision_digits=4) == float_round(record.gauge_median,
                                                                                         precision_digits=4) and float_round(
                        line_sq.dimension_1, precision_digits=4) == float_round(record.dimension_1,
                                                                                precision_digits=4) and float_round(
                        line_sq.dimension_2, precision_digits=4) == float_round(record.dimension_2, precision_digits=4):
                        total_weight_per_ft = line_sq.weight_per_ft
            elif record.gauge_median and record.gauge_id and not record.dimension_1:
                if record.product_id and not record.grade_id:
                    for line_sq in record.product_id.product_weight_sqft_ids:
                        if float_round(line_sq.thickness, precision_digits=4) == float_round(record.gauge_median,
                                                                                             precision_digits=4):
                            total_weight_per_ft = line_sq.weight_per_ft
                else:
                    for line_sq in record.product_id.product_weight_sqft_ids:
                        if float_round(line_sq.thickness, precision_digits=4) == float_round(record.gauge_median,
                                                                                             precision_digits=4) and line_sq.gauge_id.id == record.gauge_id.id:
                            total_weight_per_ft = line_sq.weight_per_ft
            elif record.gauge_id and record.gauge_median and record.dimension_1:
                for line_sq in record.product_id.product_weight_sqft_ids:
                    if float_round(line_sq.thickness, precision_digits=4) == float_round(record.gauge_median,
                                                                                         precision_digits=4) and float_round(
                        line_sq.dimension_1, precision_digits=4) == float_round(record.dimension_1,
                                                                                precision_digits=4) and line_sq.gauge_id.id == record.gauge_id.id:
                        total_weight_per_ft = line_sq.weight_per_ft
            elif record.gauge_median and record.dimension_1:
                for line_sq in record.product_id.product_weight_sqft_ids:
                    if float_round(line_sq.thickness, precision_digits=4) == float_round(record.gauge_median,
                                                                                         precision_digits=4) and float_round(
                        line_sq.dimension_1, precision_digits=4) == float_round(record.dimension_1,
                                                                                precision_digits=4):
                        total_weight_per_ft = line_sq.weight_per_ft
            elif record.gauge_median:
                if record.product_id and not record.grade_id:
                    for line_sq in record.product_id.product_weight_sqft_ids:
                        if float_round(line_sq.thickness, precision_digits=4) == float_round(record.gauge_median,
                                                                                             precision_digits=4):
                            total_weight_per_ft = line_sq.weight_per_ft
                else:
                    for line_sq in record.product_id.product_weight_sqft_ids:
                        if float_round(line_sq.thickness, precision_digits=4) == float_round(record.gauge_median,
                                                                                             precision_digits=4) and line_sq.gauge_id.id == record.gauge_id.id:
                            total_weight_per_ft = line_sq.weight_per_ft
            elif record.dimension_1:
                for line_sq in record.product_id.product_weight_sqft_ids:
                    if float_round(line_sq.dimension_1, precision_digits=4) == float_round(record.dimension_1,
                                                                                           precision_digits=4):
                        total_weight_per_ft = line_sq.weight_per_ft

            record.weight_per_ft = total_weight_per_ft

    @api.depends('gauge_id', 'gauge_median', 'dimension_1', 'grade_id')
    def _compute_weight_per_sqft(self):
        for record in self:
            if record.gauge_id:
                if record.product_id and not record.grade_id:
                    for line_sq in record.product_id.product_weight_sqft_ids:
                        if line_sq.gauge_id.id == record.gauge_id.id:
                            record.weight_per_sqft = line_sq.weight_per_sqft
                else:
                    for line_sq in record.product_id.product_weight_sqft_ids:
                        if line_sq.gauge_id.id == record.gauge_id.id and line_sq.grade_id.id == record.grade_id.id:
                            record.weight_per_sqft = line_sq.weight_per_sqft
            elif record.gauge_median and not record.gauge_id and not record.dimension_1:
                if record.product_id and not record.grade_id:
                    for line_sq in record.product_id.product_weight_sqft_ids:
                        if float_round(line_sq.thickness, precision_digits=4) == float_round(record.gauge_median,
                                                                                             precision_digits=4):
                            record.weight_per_sqft = line_sq.weight_per_sqft
                else:
                    for line_sq in record.product_id.product_weight_sqft_ids:
                        if float_round(line_sq.thickness, precision_digits=4) == float_round(record.gauge_median,
                                                                                             precision_digits=4) and line_sq.grade_id.id == record.grade_id.id:
                            record.weight_per_sqft = line_sq.weight_per_sqft
            elif record.gauge_median and record.dimension_1 and not record.gauge_id:
                if record.product_id:
                    for line_sq in record.product_id.product_weight_sqft_ids:
                        if float_round(line_sq.thickness, precision_digits=4) == float_round(record.gauge_median,
                                                                                             precision_digits=4) and float_round(
                            line_sq.dimension_1, precision_digits=4) == float_round(record.dimension_1,
                                                                                    precision_digits=4):
                            record.weight_per_sqft = line_sq.weight_per_sqft
            else:
                record.weight_per_sqft = 0.00

    @api.onchange('product_id')
    def _onchange_sq_ft_piece(self):
        length_inches = 0
        width_inches = 0
        for line in self:
            try:
                attr_length = self.product_id.product_template_attribute_value_ids.filtered(
                    lambda x: x.attribute_id.name == 'LENGTH')
                attr_width = self.product_id.product_template_attribute_value_ids.filtered(
                    lambda x: x.attribute_id.name == 'WIDTH')
                if (attr_length and is_float_value(attr_length.name)) and (
                        attr_width and is_float_value(attr_width.name)):
                    length_inches = float(attr_length.name)
                    width_inches = float(attr_width.name)
                if width_inches and length_inches:
                    line.sq_ft_piece = ((width_inches / 12) * (length_inches / 12))
            except Exception as e:
                line.sq_ft_piece = 0.0

    @api.depends('weight_per_ft', 'product_uom_qty')
    def _compute_foot_to_pound(self):
        for rec in self:
            if rec.weight_per_ft > 0 and rec.product_uom_qty > 0:
                rec.foot_to_pound = rec.weight_per_ft * rec.product_uom_qty
            else:
                rec.foot_to_pound = False

    # # onchange method for field Weight/ft calculation
    # @api.onchange('weight_per_sheet', 'length_min')
    # def _onchange_weight_per_ft(self):
    #     for line in self:
    #         try:
    #             if line.weight_per_sheet and line.length_min:
    #                 line.weight_per_ft = ((line.weight_per_sheet / line.length_min) * 12)
    #         except Exception as e:
    #             line.weight_per_ft = 0.0

    # @api.onchange('gauge_median', 'product_id.product_tmpl_id.custom_density')
    # def _onchange_weight_per_sqft(self):
    #     for line in self:
    #         try:
    #             if line.gauge_median and line.product_id.product_tmpl_id.custom_density:
    #                 line.weight_per_sqft = (line.gauge_median * line.product_id.product_tmpl_id.custom_density * 144)
    #         except Exception as e:
    #             line.weight_per_sqft = 0.0

    # onchange method for weight_per_sheet calculation
    @api.onchange('weight_per_sqft', 'sq_ft_piece', 'weight_per_ft', 'length_min')
    def _onchange_weight_per_sheet(self):
        for line in self:
            if line.hide_angle_type_product or line.hide_bar_type_product or line.hide_square_type_product or line.hide_rectangular_tube_type_product or line.hide_flat_square_bar_type_product:
                try:
                    if line.weight_per_ft and line.length_min:
                        line.weight_per_sheet = (line.weight_per_ft * (line.length_min / 12))
                except Exception as e:
                    line.weight_per_sheet = 0.0
            else:
                try:
                    if line.weight_per_sqft and line.sq_ft_piece:
                        line.weight_per_sheet = (
                                line.weight_per_sqft * line.sq_ft_piece)
                except Exception as e:
                    line.weight_per_sheet = 0.0

    # onchange method for weight_calculated calculation
    @api.onchange('weight_per_sheet', 'number_of_coil')
    def _onchange_weight_calculated(self):
        for line in self:
            try:
                if line.weight_per_sheet and line.number_of_coil:
                    line.weight_calculated = (line.weight_per_sheet * line.number_of_coil)

            except Exception as e:
                line.weight_calculated = 0.0

    # onchange method for total_footage calculation
    @api.onchange('total_inches')
    def _onchange_total_footage(self):
        for line in self:
            try:
                if line.total_inches:
                    line.total_footage = (line.total_inches / 12)
            except Exception as e:
                line.total_footage = 0.0

    # onchange for 'total_inches' calculation
    # @api.onchange('length_min', 'number_of_coil')
    # def _onchange_total_inches(self):
    #     for line in self:
    #         try:
    #             if line.length_min and line.number_of_coil:
    #                 line.total_inches = (line.length_min * line.number_of_coil)
    #         except Exception as e:
    #             line.total_inches = 0.0

    # onchange method for price_per_piece calculation
    @api.onchange('new_price_subtotal', 'number_of_coil')
    def _onchange_price_per_piece(self):
        for line in self:
            try:
                if line.new_price_subtotal and line.number_of_coil:
                    line.price_per_piece = (line.new_price_subtotal / line.number_of_coil)
            except Exception as e:
                line.price_per_piece = 0.0

    # onchange method for price_per_ft calculation
    @api.onchange('new_price_subtotal', 'total_footage')
    def _onchange_price_per_ft(self):
        for line in self:
            try:
                if line.new_price_subtotal and line.total_footage:
                    line.price_per_ft = (line.new_price_subtotal / line.total_footage)
            except Exception as e:
                line.price_per_ft = 0.0

    # onchange method for price_per_lb calculation
    @api.onchange('new_price_subtotal', 'weight_calculated')
    def _onchange_price_per_lb(self):
        for line in self:
            try:
                if line.new_price_subtotal and line.weight_calculated:
                    line.price_per_lb = (line.new_price_subtotal / line.weight_calculated)
            except Exception as e:
                line.price_per_lb = 0.0

    @api.depends('width_min', 'product_uom_qty')
    def _compute_piw(self):
        try:
            for rec in self:
                if rec.product_uom_qty > 0 and rec.width_min > 0:
                    rec.piw = rec.product_uom_qty / rec.width_min
                else:
                    rec.piw = False
        except Exception as e:
            self.piw = False

    @api.depends('product_id')
    def _compute_hide_sheet_type_product(self):
        hide_sheet_type_product = False
        for line in self:
            for attribute_line in line.product_id.product_template_attribute_value_ids:
                if ((attribute_line.product_attribute_value_id.name == 'SHEET') or (
                        attribute_line.product_attribute_value_id.name == 'PLATE')):
                    hide_sheet_type_product = True
            line.hide_sheet_type_product = hide_sheet_type_product

    @api.depends('product_id')
    def _compute_hide_angle_type_product(self):
        hide_angle_type_product = False
        for line in self:
            for attribute_line in line.product_id.product_template_attribute_value_ids:
                if attribute_line.product_attribute_value_id.name == 'ANGLE':
                    hide_angle_type_product = True
            line.hide_angle_type_product = hide_angle_type_product

    # onchange method to calculate total length in inches
    @api.onchange('length_3_min', 'length_3_max')
    def _onchange_length_3(self):
        for line in self:
            if line.hide_angle_type_product or line.hide_bar_type_product or line.hide_square_type_product or line.hide_rectangular_tube_type_product or line.hide_flat_square_bar_type_product:
                try:
                    if line.length_3_min or line.length_3_max:
                        # assign vale to length_min from length_3_min value in foot plus length_3_max value in inches
                        line.length_min = (line.length_3_min * 12) + line.length_3_max
                except Exception as e:
                    pass

    @api.depends('product_id.product_template_attribute_value_ids')
    def _compute_length_min_hide(self):
        length_min_hide = False
        for line in self:
            for attribute_line in line.product_id.product_template_attribute_value_ids:
                if (attribute_line.product_attribute_value_id.name == 'COIL') or (
                        attribute_line.product_attribute_value_id.name == 'PREPAINTED'):
                    length_min_hide = True
            line.length_min_hide = length_min_hide

    # onchange method for gauge_id
    @api.onchange('gauge_id')
    def _onchange_gauge_id(self):
        for line in self:
            if line.gauge_id:
                line.gauge_median = line.gauge_id.gauge_median if line.gauge_id.gauge_median else 0.0
                line.thickness_min = line.gauge_id.gauge_min if line.gauge_id.gauge_min else 0.0
                line.thickness_max = line.gauge_id.gauge_max if line.gauge_id.gauge_max else 0.0

    @api.depends('product_uom_qty', 'discount', 'price_unit', 'tax_id', 'price_uom', 'number_of_coil')
    def _compute_amount(self):
        """
        Compute the amounts of the SO line.
        """
        for line in self:
            price = line.price_unit * (1 - (line.discount or 0.0) / 100.0)
            updated_subtotal = 0
            each_qty = 0
            if price or line.product_uom or line.price_uom or line.number_of_coil:
                each_qty = line.number_of_coil if (
                        line.product_uom.name == 'Each' and not line.product_type_default == 'misc' and (
                        line.cut_type and line.cut_type != 'coil_rectangle')) else line.product_uom_qty
                base_product_qty = each_qty
                base_uom = line.product_uom
                current_price_uom = line.price_uom
                current_unit_price = line.price_unit
                updated_subtotal = current_price_uom._compute_price(current_unit_price,
                                                                    base_uom) * base_product_qty
            taxes = line.tax_id.compute_all(price, line.order_id.currency_id, line.product_uom_qty,
                                            product=line.product_id, partner=line.order_id.partner_shipping_id,
                                            price_uom_subtotal=updated_subtotal)
            line.update({
                'price_tax': sum(t.get('amount', 0.0) for t in taxes.get('taxes', [])),
                'price_total': taxes['total_included'],
                'price_subtotal': taxes['total_excluded'],
                'new_price_subtotal': updated_subtotal,
                'product_uom_qty': each_qty if line.product_uom.name == 'Each' else line.product_uom_qty,
            })
            if self.env.context.get('import_file', False) and not self.env.user.user_has_groups(
                    'account.group_account_manager'):
                line.tax_id.invalidate_cache(['invoice_repartition_line_ids'], [line.tax_id.id])

    @api.onchange('product_id', 'gauge_id', 'gauge_median', 'thickness_min', 'thickness_max', 'width_min', 'width_max',
                  'length_min', 'length_max',
                  'number_of_coil',
                  'coating_weight_id', 'grade_id', 'id_min', 'id_max', 'od_min', 'od_max',
                  'oil_dry_id', 'nct_ct_id', 'piw', 'cut_type', 'cut_length', 'cut_width',
                  'cut_diameter', 'cut_outer_diameter', 'cut_inner_diameter', 'long_length', 'additional_description',
                  'customer_part_number', )
    def product_id_desc_change(self):
        description = ""
        if self.product_id:
            product = self.product_id.with_context(
                lang=get_lang(self.env, self.order_id.partner_id.lang).code,
                partner=self.order_id.partner_id,
                quantity=self.product_uom_qty,
                date=self.order_id.date_order,
                pricelist=self.order_id.pricelist_id.id,
                uom=self.product_uom.id
            )
            uom_each_id = self._default_uom()
            if uom_each_id:
                self.product_uom = uom_each_id
            self.weight_per_sqft = self.product_id.weight_per_sqft if self.product_id.weight_per_sqft else 0.0
            self.weight_per_ft = self.product_id.weight_per_ft if self.product_id.weight_per_ft else 0.0
            # self.weight_per_sheet = self.product_id.weight_per_piece if self.product_id.product_type == 'long'

            # description += self.get_sale_order_line_multiline_description_sale(product) + " \n"
            description += self.product_id.product_description
            if self.product_type_default == 'misc':
                self.cutting_method = 'does_not_apply'

            if self.product_type_default == 'long':
                if self.long_length:
                    self.cut_type = ''
                    description += (" Length(inches) - " + str(self.long_length)) + " \n"

            if self.cut_type and self.product_type_default == 'short' and self.related_product_type != 'service':
                if self.cut_type == 'rectangle':
                    description += " Rectangle"
                elif self.cut_type == 'circle':
                    description += " Circle"
                elif self.cut_type == 'ring':
                    description += " Ring"
                elif self.cut_type == 'dwg_rectangle':
                    description += " DWG"
                elif self.cut_type == 'coil_rectangle':
                    description += " Coil"
                if self.cut_width and self.cut_type in ['rectangle', 'dwg_rectangle', 'coil_rectangle']:
                    if self.cut_type == 'coil_rectangle':
                        description += (" " + str(self.cut_width))
                    else:
                        description += (" " + str(self.cut_width)) + " x"
                if self.cut_length and self.cut_type in ['rectangle', 'dwg_rectangle']:
                    description += (" " + str(self.cut_length))
                if self.cut_diameter and self.cut_type == 'circle':
                    description += (" " + str(self.cut_diameter)) + " OD"
                if self.cut_outer_diameter and self.cut_type == 'ring':
                    description += (" " + str(self.cut_outer_diameter)) + " OD x"
                if self.cut_inner_diameter and self.cut_type == 'ring':
                    description += (" " + str(self.cut_inner_diameter)) + " ID"
            if self.customer_part_number:
                description += ("\n CP# - " + str(self.customer_part_number)) + " \n"
            if self.gauge_id and not self.hide_angle_type_product:
                description += ("Gauge - " + str(self.gauge_id.name)) + " \n"
            # if self.gauge_median and not self.hide_angle_type_product:
            #     description += ("Gauge Median - " + str(self.gauge_median)) + " \n"
            if self.gauge_median and not self.hide_sheet_type_product:
                description += ("Thickness - " + str(round(self.gauge_median, 4)))
            # if self.thickness_max and not self.hide_angle_type_product:
            #     description += ("- " + str(round(self.thickness_max, 4))) + " \n"
            if (self.width_min or self.width_max) and not self.hide_angle_type_product:
                description += ("\nWidth - " + str(round(self.width_min, 4)))
            if (self.width_max) and not self.hide_angle_type_product:
                description += ("-" + str(round(self.width_max, 4))) + " \n"
            if (self.dimension_1 or self.dimension_2):
                description += ("\nDimension - " + str(round(self.dimension_1, 4))) + "-" + str(
                    round(self.dimension_2, 4)) + " \n"
            # if self.length_min and not self.length_min_hide:
            #     description += ("\nLength - " + str(round(self.length_min, 4)))
            # if self.length_max and not self.length_min_hide and not self.hide_angle_type_product:
            #     description += ("- " + str(round(self.length_max, 4))) + " \n"
            if self.number_of_coil and self.hide_angle_type_product:
                description += ("\nNo. of Pcs - " + str(self.number_of_coil)) + " \n"
            if self.coating_weight_id:
                description += ("\nCoating Weight - " + str(self.coating_weight_id.name)) + " \n"
            if self.grade_id:
                description += ("\nGrade - " + str(self.grade_id.name)) + " \n"
            if (self.id_min or self.id_max) and self.length_min_hide:
                description += ("ID(Min/Max) - " + str(round(self.id_min, 4))) + "-" + str(
                    round(self.id_max, 4)) + " \n"
            if (self.od_min or self.od_max) and self.length_min_hide:
                description += ("OD(Min/Max) - " + str(round(self.od_min, 4))) + "-" + str(
                    round(self.od_max, 4)) + " \n"
            if self.oil_dry_id:
                description += ("Oil/Dry - " + str(self.oil_dry_id.name)) + " \n"
            if self.nct_ct_id:
                description += ("NCT/CT - " + str(self.nct_ct_id.name)) + " \n"
            if self.piw and self.length_min_hide:
                description += ("\nPIW - " + str(self.piw)) + " \n"
            if self.additional_description:
                description += " " + self.additional_description
        description = '\n'.join([line for line in description.split('\n') if line.strip()])
        self.update({'name': description})
        self.onchange_id_measurement()
        self.onchange_max_weight()

    def _action_launch_stock_rule(self, previous_product_uom_qty=False):
        """
        Launch procurement group run method with required/custom fields genrated by a
        sale order line. procurement group will launch '_run_pull', '_run_buy' or '_run_manufacture'
        depending on the sale order line product rule.
        """
        precision = self.env['decimal.precision'].precision_get('Product Unit of Measure')
        procurements = []
        for line in self:
            if line.state != 'sale' or not line.product_id.type in ('consu', 'product'):
                continue
            qty = line._get_qty_procurement(previous_product_uom_qty)
            if float_compare(qty, line.product_uom_qty, precision_digits=precision) >= 0:
                continue

            group_id = line._get_procurement_group()
            if not group_id:
                group_id = self.env['procurement.group'].create(line._prepare_procurement_group_vals())
                line.order_id.procurement_group_id = group_id
            else:
                # In case the procurement group is already created and the order was
                # cancelled, we need to update certain values of the group.
                updated_vals = {}
                if group_id.partner_id != line.order_id.partner_shipping_id:
                    updated_vals.update({'partner_id': line.order_id.partner_shipping_id.id})
                if group_id.move_type != line.order_id.picking_policy:
                    updated_vals.update({'move_type': line.order_id.picking_policy})
                if updated_vals:
                    group_id.write(updated_vals)

            values = line._prepare_procurement_values(group_id=group_id)
            product_qty = line.product_uom_qty - qty
            previous_product_qty = product_qty
            line_uom = line.product_uom
            quant_uom = line.product_id.uom_id
            product_qty, procurement_uom = line_uom._adjust_uom_quantities(product_qty, quant_uom)

            product_qty = product_qty if not (
                    line.product_uom.name == 'inches' or line.product_uom.name == 'Each' or line.product_uom.name == 'foot(ft)') else line.billing_weight
            procurement_uom = procurement_uom if not (
                    line.product_uom.name == 'inches' or line.product_uom.name == 'Each' or line.product_uom.name == 'foot(ft)') else line.product_id.uom_id
            procurements.append(self.env['procurement.group'].Procurement(
                line.product_id, product_qty, procurement_uom,
                line.order_id.partner_shipping_id.property_stock_customer,
                line.name, line.order_id.name, line.order_id.company_id, values))
        # print("rocurements=====================", procurements)
        if procurements:
            self.env['procurement.group'].run(procurements)
        return True

    # override method _prepare_invoice_line with super
    # 'custom_sequence': self.custom_sequence or 0
    def _prepare_invoice_line(self):
        res = super(SaleOrderLine, self)._prepare_invoice_line()
        res.update({'price_uom': self.price_uom.id or False, 'no_of_pieces': self.number_of_coil or 0,
                    'price_per_lb': self.price_per_lb or 0.00})
        return res

    @api.depends('move_ids.state', 'move_ids.scrapped', 'move_ids.product_uom_qty', 'move_ids.product_uom')
    def _compute_qty_delivered(self):
        super(SaleOrderLine, self)._compute_qty_delivered()
        for line in self:
            if line.qty_delivered_method == 'stock_move':
                qty = 0.0
                outgoing_moves, incoming_moves = line._get_outgoing_incoming_moves()
                processed_moves = set()  # Track processed moves to avoid double-counting
                processed_lot_ids_by_picking = {}  # Track processed lot_ids per picking
                # Process outgoing moves
                for move in outgoing_moves:
                    if move.state != 'done':
                        continue
                    # Filter out done moves that are not scrapped and belong to the sale line
                    outgoing_done_moves = outgoing_moves.filtered(
                        lambda m: not m.scrapped and m.sale_line_id == line and m not in processed_moves
                    )

                    move_lines = outgoing_done_moves.mapped('picking_id.move_line_ids_without_package').filtered(
                        lambda
                            ml: ml.product_id == line.product_id and ml.state == 'done' and ml.sale_order_line_id == line
                    )
                    # Initialize a lot tracking for the current picking
                    processed_lot_ids = processed_lot_ids_by_picking.setdefault(move.picking_id.id, set())
                    for ml in move_lines:
                        # Allow same lot_id if it belongs to a different picking
                        if ml.lot_id not in processed_lot_ids:
                            # Handle according to the unit of measure
                            if line.product_uom.name == 'inches' or line.product_uom.name == 'foot(ft)':
                                qty += ml.done_ft
                            elif line.product_uom.name == 'Each':
                                qty += ml.number_of_pcs
                            else:
                                qty += move.product_uom._compute_quantity(move.product_uom_qty, line.product_uom,
                                                                          rounding_method='HALF-UP', round=False)

                            # Mark lot_id and move as processed
                            processed_lot_ids.add(ml.lot_id)
                            processed_moves.add(ml.move_id)

                # Process incoming moves (returns, cancellations)
                for move in incoming_moves:
                    if move.state != 'done':
                        continue
                    # Filter out done moves that are not scrapped and belong to the sale line
                    incoming_done_moves = incoming_moves.filtered(
                        lambda m: not m.scrapped and m.sale_line_id == line
                    )
                    move_lines = incoming_done_moves
                    # Initialize a lot tracking for the current picking
                    processed_lot_ids = processed_lot_ids_by_picking.setdefault(move.picking_id.id, set())
                    for ml in move_lines:
                        # Allow same lot_id if it belongs to a different picking
                        if ml.lot_id not in processed_lot_ids:
                            # Handle according to the unit of measure
                            if line.product_uom.name == 'inches':
                                qty -= ml.lot_id.long_length * ml.number_of_pcs
                            elif line.product_uom.name == 'foot(ft)':
                                qty -= ((ml.lot_id.long_length * ml.number_of_pcs) / 12.0)
                            elif line.product_uom.name == 'Each':
                                qty -= ml.number_of_pcs
                            else:
                                qty -= move.product_uom._compute_quantity(move.product_uom_qty, line.product_uom,
                                                                          rounding_method='HALF-UP', round=False)

                            # Mark lot_id and move as processed
                            processed_lot_ids.add(ml.lot_id)

                # Set the computed quantity to the sale order line
                line.qty_delivered = qty

    @api.onchange('product_id')
    def _onchange_product_id_reset_measurements(self):

        if not self.product_id:
            return

        # 1. Clear Measurement Fields
        self.new_price_subtotal = 0.0
        self.total_footage = 0.0
        self.weight_per_sqft = 0.0
        self.product_uom_qty = 0.0
        self.price_unit = 0.0
        self.long_length_foot = 0.0
        self.thickness_min = 0.0
        self.thickness_max = 0.0
        self.gauge_median = 0.0

        self.width_min = 0.0
        self.width_max = 0.0

        self.length_min = 0.0
        self.length_max = 0.0
        self.long_length = 0.0
        self.cut_length = 0.0
        self.cut_width = 0.0
        self.cut_diameter = 0.0
        self.cut_inner_diameter = 0.0
        self.cut_outer_diameter = 0.0

        self.weight_calculated = 0.0
        self.weight_per_sheet = 0.0

        self.product_uom_qty = 0.0
        self.number_of_coil = 0  # Reset pieces/coils count as well

    # @api.depends('move_ids.state', 'move_ids.scrapped', 'move_ids.product_uom_qty', 'move_ids.product_uom')
    # def _compute_qty_delivered(self):
    #     super(Sale_Order_Line, self)._compute_qty_delivered()
    #     for line in self:  # TODO: maybe one day, this should be done in SQL for performance sake
    #         delivered_footage = 0
    #         if line.product_uom.name == 'foot(ft)':
    #             done_pickings = line.order_id.picking_ids.filtered(lambda l: l.state == 'done')
    #             if done_pickings:
    #                 for picking in done_pickings:
    #                     move_line_filter = picking.move_line_ids_without_package.filtered(
    #                         lambda ml: ml.product_id.id == line.product_id.id)
    #                     for move_line in move_line_filter:
    #                         delivered_footage += move_line.done_ft
    #         elif line.product_uom.name == 'Each':
    #             print("\n\n=======line.product_uom.name == 'Each'===================================",delivered_footage)
    #             done_pickings = line.order_id.picking_ids.filtered(lambda l: l.state == 'done')
    #             print("done_pickings=====================", done_pickings)
    #             if done_pickings:
    #                 for picking in done_pickings:
    #                     move_line_filter = picking.move_line_ids_without_package.filtered(
    #                         lambda ml: ml.product_id.id == line.product_id.id)
    #                     print("move_line_filter=====================", move_line_filter)
    #                     for move_line in move_line_filter:
    #                         delivered_footage += move_line.number_of_pcs
    #                         print("delivered_footage=====================", delivered_footage)
    #         if line.qty_delivered_method == 'stock_move':
    #             print("line.qty_delivered_method == 'stock_move'=====================")
    #             qty = 0.0
    #             outgoing_moves, incoming_moves = line._get_outgoing_incoming_moves()
    #             for move in outgoing_moves:
    #                 if move.state != 'done':
    #                     continue
    #                 print("move.product_uom_qty=====================", move.product_uom_qty)
    #                 print("move.product_uom=====================", move.product_uom)
    #                 qty += move.product_uom._compute_quantity(move.product_uom_qty, line.product_uom,
    #                                                           rounding_method='HALF-UP') if not (
    #                         line.product_uom.name == 'foot(ft)' or line.product_uom.name == 'Each') else delivered_footage
    #                 print("11111111111111111====",qty)
    #             for move in incoming_moves:
    #                 if move.state != 'done':
    #                     continue
    #                 qty -= move.product_uom._compute_quantity(move.product_uom_qty, line.product_uom,
    #                                                           rounding_method='HALF-UP') if not (
    #                         line.product_uom.name == 'foot(ft)' or line.product_uom.name == 'Each') else delivered_footage
    #                 print("222222222222222222====",qty)
    #             print("qty=====================", qty)
    #             line.qty_delivered = qty
    #             print("line.qty_delivered=====================", line.qty_delivered)


class SaleDeliveryLine(models.Model):
    _name = 'sale.delivery.line'
    _description = 'Sale Delivery Line'

    sale_delivery_line_id = fields.Many2one('sale.order')
    lot_id = fields.Many2one('stock.production.lot', string="Tag")
    product_id = fields.Many2one('product.product')
    product_qty = fields.Float("Net Weight")
    product_uom_id = fields.Many2one('uom.uom', string="UoM")
    weight = fields.Float(string="Weight")
    freight_number = fields.Many2one('freight.order', string="Freight Number")
    release_number = fields.Many2one('release.document', string='Release Number')
    delivery_number = fields.Many2one('stock.picking', string='Delivery Number')
    lot_2_id = fields.Char(string='Lot #2')
    lot_3_id = fields.Char(string='Lot #3')
    heat = fields.Char(string='Heat #')
    coating_weight_id = fields.Many2one('coating.weight', string='Coating')
    id_in = fields.Float(string='ID(in)')
    od_in = fields.Float(string='OD(in)')
    beaded = fields.Boolean(string='Beaded')
    aw = fields.Boolean(string='AW')

    width_in = fields.Float(string="Width(in)", digits=[16, 4])
    thickness_in = fields.Float(string="Thickness(in)", digits=[16, 4])
    length_in = fields.Float(string="Length(in)", digits=[16, 4])
    gauge_id = fields.Many2one('steel.gauge', string='Gauge')
    number_of_pcs = fields.Integer(string="No. of Pcs")
    grade_id = fields.Many2one('res.grade', string='Grade')
    oil_dry_id = fields.Many2one('res.oil.dry', string='Oil/Dry')
    nct_ct_id = fields.Many2one('res.nct.ct', string='NCT/CT')
    piw = fields.Integer(string='PIW')

    @api.model
    def _check_release_number(self):
        """
        Check if `release.document` exists in the system
        """
        model_obj = self.env['ir.model']
        model_id = model_obj.search([('model', '=', 'release.document')])
        return bool(model_id)

    @api.constrains('release_number')
    def _check_release_number_constrains(self):
        """
        Check if `release.document` exists before saving
        """
        if not self._check_release_number():
            pass

    @api.model
    def _check_freight_order(self):
        """
        Check if `freight.order` exists in the system
        """
        model_obj = self.env['ir.model']
        model_id = model_obj.search([('model', '=', 'freight.order')])
        return bool(model_id)

    @api.constrains('freight_number')
    def _check_freight_order_constrains(self):
        """
        Check if `freight.order` exists before saving
        """
        if not self._check_freight_order():
            pass

    @api.onchange('lot_id')
    def _onchange_release_lot(self):
        if self.lot_id:
            self.product_qty = self.lot_id.product_qty or 0.00
            self.product_id = self.lot_id.product_id.id or False


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    total_value = fields.Float(compute='_compute_total_value', store=True, string='Total Value')

    @api.depends('move_lines.stock_valuation_layer_ids.value')
    def _compute_total_value(self):
        for picking in self:
            total = 0.0
            for move in picking.move_lines:
                total += sum(layer.value for layer in move.stock_valuation_layer_ids)
            picking.total_value = total

            # Check if group_id and sale_id exist before triggering compute on sale order
            if picking.group_id and picking.group_id.sale_id:
                # Check if sale_id is a recordset or a single record
                if isinstance(picking.group_id.sale_id, models.Model):
                    # Compute PL for the single related sale order
                    picking.group_id.sale_id._compute_pl()
                else:
                    # If it's a recordset (multiple sales orders), compute PL for each
                    for sale_order in picking.group_id.sale_id:
                        sale_order._compute_pl()

    # def _compute_total_value_once(self):
    #     self._compute_total_value()
    #     # Deactivate the cron job
    #     cron = self.env.ref('m5_sale_order.cron_compute_total_value_once')
    #     if cron:
    #         cron.active = False
