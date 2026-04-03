# -*- coding: utf-8 -*-
{
    'name': "Sale Order Wizard",
    'summary': """        
        Customised Sale Order Line Wizard.
    """,
    'description': """
    """,
    'license': 'OPL-1',
    'author': 'Pragmatic TechSoft Pvt Ltd.',
    'website': 'http://www.pragtech.co.in',
    'category': 'Sale',
    'version': '13.0.0.1.9',
    'depends': ['base', 'product', 'uom', 'sale', 'sale_management', 'sale_stock', 'm10_master', 'm7_freight',
                'm8_release_document',
                'sale_product_configurator', 'stock_account'],
    'data': [
        'security/ir.model.access.csv',
        'data/access_right.xml',
        'data/ir_sequence_data.xml',
        'wizard/invoice_confirm_wizard_views.xml',
        'views/sale_views.xml',
        'views/account_move_views.xml',
        'views/assets.xml',
        'report/pro_forma_report_inherit.xml',
        'report/mail_template_inherit.xml',
        'report/report_templates.xml',
        'report/so_report_views.xml',
        'report/sale_order_template.xml',
        'report/report_so.xml',
        'report/picking_list.xml',

    ],

    'installable': True,
    'application': False,
    'auto_install': False,
}
