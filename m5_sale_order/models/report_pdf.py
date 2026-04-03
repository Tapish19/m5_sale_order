import logging
from odoo import models, api
from odoo.modules.module import get_module_resource
from odoo.tools.pdf import merge_pdf

_logger = logging.getLogger(__name__)

class MergeTermsSaleOrderReport(models.Model):
    _inherit = 'ir.actions.report'

    @api.model
    def _post_pdf(self, save_in_attachment, pdf_content=None, res_ids=None):
        """
        We only append the T&C PDF if:
          1) The report name is the sale order report (standard or custom).
          2) The Sale Order(s) are in state 'sale' or 'done'.
        """
        pdf_content = super(MergeTermsSaleOrderReport, self)._post_pdf(
            save_in_attachment, pdf_content=pdf_content, res_ids=res_ids
        )

        # Report must match the one(s) we’re targeting
        if self.report_name in [
            'sale.report_saleorder',                # Default Odoo SO report
            'm5_sale_order.morgan_so_report_slip',  # Example custom SO report name
        ]:
            # Fetch the sale orders for these res_ids
            orders = self.env['sale.order'].browse(res_ids)

            # Decide if we want to append T&C:
            # Only if at least one order is in 'sale' or 'done'
            # (Alternatively, require *all* to be confirmed, see note below.)
            is_confirmed_order = any(order.state in ('sale', 'done') for order in orders)
            if is_confirmed_order:
                _logger.info(
                    "Appending T&C PDF for some confirmed Sale Orders (state='sale' or 'done'). report_name=%s",
                    self.report_name,
                )
                # Merge the T&C PDF
                pdf_content = self._merge_tnc(pdf_content)
            else:
                _logger.info(
                    "All orders are still Quotations (draft/sent). Skipping T&C merge. report_name=%s",
                    self.report_name,
                )

        return pdf_content

    def _merge_tnc(self, pdf_content):
        """
        Helper method to load and merge the T&C PDF with the existing PDF content.
        """
        pdf_path = get_module_resource('m5_sale_order', 'static/pdf', 'terms_and_conditions.pdf')
        if pdf_path:
            _logger.info("Found T&C PDF at %s. Proceeding to merge.", pdf_path)
            with open(pdf_path, 'rb') as f:
                terms_pdf_bytes = f.read()
            pdf_content = merge_pdf([pdf_content, terms_pdf_bytes])
            _logger.info("Successfully appended T&C to the PDF.")
        else:
            _logger.warning(
                "T&C file not found: m5_sale_order/static/pdf/terms_and_conditions.pdf"
            )
        return pdf_content