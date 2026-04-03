from odoo import api, fields, models, tools, _
from odoo.addons.m18_tools.float_util import is_float_value
from odoo.exceptions import UserError, ValidationError


class ProductTemplateAttributeValueInherit(models.Model):
    _inherit = "product.template.attribute.value"

    def _get_combination_name(self):
        combination_names = []
        product_template_attribute_values = self._without_no_variant_attributes()._filter_single_value_lines()
        # print("\n\n==================product_template_attribute_values", product_template_attribute_values)
        product_template_attribute_values_names = product_template_attribute_values.mapped('name')
        # print("\n\n==================product_template_attribute_values_names", product_template_attribute_values_names)
        if 'SHEET' in product_template_attribute_values_names:
            x_combination = []
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name in ['WIDTH', 'LENGTH']):
                if ptav.attribute_id.name == 'WIDTH':
                    x_combination.insert(0, f'{ptav.name}"')
                if ptav.attribute_id.name == 'LENGTH':
                    x_combination.insert(1, f'{ptav.name}"')
            x_combination_name = "x".join(x_combination)
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name not in ['WIDTH', 'LENGTH']):
                if ptav.attribute_id.name == 'GAUGE':
                    combination_names.append(f"{ptav.name}GA")
                elif ptav.attribute_id.name == 'DIMENSION 1':
                    combination_names.append(f'{ptav.name}"')
                elif ptav.attribute_id.name == 'DIMENSION 2':
                    combination_names.append(f'{ptav.name}"')
                else:
                    combination_names.append(f"{ptav.name}")
            combination_names.insert(2, x_combination_name)
            combination_name = " ".join(combination_names)
            # print("\n\n==================combination_name", combination_name)
            return combination_name
        elif 'ANGLE' in product_template_attribute_values_names:
            x_combination = []
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name in ['DIMENSION 1', 'DIMENSION 2', 'THICKNESS',
                                                                        'LENGTH']):
                if ptav.attribute_id.name == 'DIMENSION 1':
                    x_combination.insert(0, f'{ptav.name}"')
                if ptav.attribute_id.name == 'DIMENSION 2':
                    x_combination.insert(1, f'{ptav.name}"')
                if ptav.attribute_id.name == 'THICKNESS':
                    x_combination.insert(2, f'{ptav.name}"')
                if ptav.attribute_id.name == 'LENGTH':
                    x_combination.insert(3, f'{ptav.name}"')
            x_combination_name = "x".join(x_combination)
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name not in ['DIMENSION 1', 'DIMENSION 2', 'THICKNESS',
                                                                            'LENGTH']):
                if ptav.attribute_id.name == 'GAUGE':
                    combination_names.append(f"{ptav.name}GA")
                elif ptav.attribute_id.name == 'WIDTH':
                    combination_names.append(f'{ptav.name}"')
                else:
                    combination_names.append(f"{ptav.name}")
            combination_names.insert(1, x_combination_name)
            combination_name = " ".join(combination_names)
            return combination_name
        elif 'CHANNEL' in product_template_attribute_values_names:
            x_combination = []
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name in ['DIMENSION 1', 'LENGTH']):
                if ptav.attribute_id.name == 'DIMENSION 1':
                    x_combination.insert(0, f'{ptav.name}"')
                if ptav.attribute_id.name == 'LENGTH':
                    x_combination.insert(1, f'{ptav.name}"')
            x_combination_name = "x".join(x_combination)
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name not in ['DIMENSION 1', 'LENGTH']):
                if ptav.attribute_id.name == 'GAUGE':
                    combination_names.append(f"{ptav.name}GA")
                elif ptav.attribute_id.name == 'WIDTH':
                    combination_names.append(f'{ptav.name}"')
                elif ptav.attribute_id.name == 'DIMENSION 2':
                    combination_names.append(f'{ptav.name}"')
                else:
                    combination_names.append(f"{ptav.name}")
            combination_names.insert(2, x_combination_name)
            combination_name = " ".join(combination_names)
            return combination_name
        elif 'FLAT' in product_template_attribute_values_names:
            x_combination = []
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name in ['THICKNESS', 'DIMENSION 1', 'LENGTH']):
                if ptav.attribute_id.name == 'THICKNESS':
                    x_combination.insert(0, f'{ptav.name}"')
                if ptav.attribute_id.name == 'DIMENSION 1':
                    x_combination.insert(1, f'{ptav.name}"')
                if ptav.attribute_id.name == 'LENGTH':
                    x_combination.insert(2, f'{ptav.name}"')
            x_combination_name = "x".join(x_combination)
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name not in ['THICKNESS', 'DIMENSION 1', 'LENGTH']):
                if ptav.attribute_id.name == 'GAUGE':
                    combination_names.append(f"{ptav.name}GA")
                elif ptav.attribute_id.name == 'WIDTH':
                    combination_names.append(f'{ptav.name}"')
                elif ptav.attribute_id.name == 'DIMENSION 2':
                    combination_names.append(f'{ptav.name}"')
                else:
                    combination_names.append(f"{ptav.name}")
            combination_names.insert(1, x_combination_name)
            combination_name = " ".join(combination_names)
            return combination_name
        elif 'PLATE' in product_template_attribute_values_names:
            x_combination = []
            grade_names = []
            shape_names = []
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name in ['THICKNESS', 'DIMENSION 1', 'WIDTH', 'LENGTH']):
                if ptav.attribute_id.name == 'THICKNESS':
                    x_combination.insert(0, f'{ptav.name}"')
                if ptav.attribute_id.name == 'DIMENSION 1':
                    x_combination.insert(1, f'{ptav.name}"')
                if ptav.attribute_id.name == 'WIDTH':
                    x_combination.insert(2, f'{ptav.name}"')
                if ptav.attribute_id.name == 'LENGTH':
                    x_combination.insert(3, f'{ptav.name}"')
            # print("x_combination====plate", x_combination)
            x_combination_name = "x".join(x_combination)
            # print("\nx_combination_name-----plate", x_combination_name)
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name not in ['THICKNESS', 'DIMENSION 1', 'WIDTH',
                                                                            'LENGTH']):
                if ptav.attribute_id.name == 'GAUGE':
                    combination_names.append(f"{ptav.name}GA")
                elif ptav.attribute_id.name == 'DIMENSION 2':
                    combination_names.append(f'{ptav.name}"')
                elif ptav.attribute_id.name == 'GRADE':
                    grade_names.append(f'{ptav.name}')
                    # print("gradeeeeeeeeee====plate", combination_names)
                elif ptav.attribute_id.name == 'SHAPE':
                    shape_names.append(f'{ptav.name}')
                else:
                    # print("sellllllllllllllllllllllll")
                    combination_names.append(f"{ptav.name}")
            combination_names.insert(1, x_combination_name)
            combination_name = " ".join(grade_names + shape_names + combination_names)
            # print("\n\ncombination_name====plate", combination_name)
            return combination_name
        elif 'ROUND TUBE' in product_template_attribute_values_names:
            x_combination = []
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name in ['DIMENSION 1', 'THICKNESS', 'LENGTH']):
                if ptav.attribute_id.name == 'DIMENSION 1':
                    x_combination.insert(0, f'{ptav.name}"')
                if ptav.attribute_id.name == 'THICKNESS':
                    x_combination.insert(1, f'{ptav.name}"WALL')
                if ptav.attribute_id.name == 'LENGTH':
                    x_combination.insert(2, f'{ptav.name}"')
            x_combination_name = "x".join(x_combination)
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name not in ['DIMENSION 1', 'THICKNESS', 'LENGTH']):
                if ptav.attribute_id.name == 'GAUGE':
                    combination_names.append(f"{ptav.name}GA")
                elif ptav.attribute_id.name == 'WIDTH':
                    combination_names.append(f'{ptav.name}"')
                elif ptav.attribute_id.name == 'DIMENSION 2':
                    combination_names.append(f'{ptav.name}"')
                else:
                    combination_names.append(f"{ptav.name}")
            combination_names.insert(1, x_combination_name)
            combination_name = " ".join(combination_names)
            return combination_name
        elif 'RECTANGULAR TUBE' in product_template_attribute_values_names or 'SQUARE TUBE' in product_template_attribute_values_names:
            x_combination = []
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name in ['DIMENSION 1', 'DIMENSION 2', 'THICKNESS',
                                                                        'LENGTH']):
                if ptav.attribute_id.name == 'DIMENSION 1':
                    x_combination.insert(0, f'{ptav.name}"')
                if ptav.attribute_id.name == 'DIMENSION 2':
                    x_combination.insert(1, f'{ptav.name}"')
                if ptav.attribute_id.name == 'THICKNESS':
                    x_combination.insert(2, f'{ptav.name}"WALL')
                if ptav.attribute_id.name == 'LENGTH':
                    x_combination.insert(3, f'{ptav.name}"')
            x_combination_name = "x".join(x_combination)
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name not in ['DIMENSION 1', 'DIMENSION 2', 'THICKNESS',
                                                                            'WALL', 'LENGTH']):
                if ptav.attribute_id.name == 'GAUGE':
                    combination_names.append(f"{ptav.name}GA")
                elif ptav.attribute_id.name == 'WIDTH':
                    combination_names.append(f'{ptav.name}"')
                else:
                    combination_names.append(f"{ptav.name}")
            combination_names.insert(1, x_combination_name)
            combination_name = " ".join(combination_names)
            return combination_name
        elif 'ROUND BAR' in product_template_attribute_values_names or 'SQUARE BAR' in product_template_attribute_values_names or 'HEX' in product_template_attribute_values_names or 'PIPE' in product_template_attribute_values_names:
            x_combination = []
            grade_names = []
            shape_names = []
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name in ['THICKNESS']):
                if ptav.attribute_id.name == 'THICKNESS':
                    x_combination.insert(0, f'{ptav.name}"')
            x_combination_name = "x".join(x_combination)
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name not in ['THICKNESS']):
                if ptav.attribute_id.name == 'GAUGE':
                    combination_names.append(f"{ptav.name}GA")
                elif ptav.attribute_id.name == 'WIDTH':
                    combination_names.append(f'{ptav.name}"')
                elif ptav.attribute_id.name == 'DIMENSION 2':
                    combination_names.append(f'{ptav.name}"')
                elif ptav.attribute_id.name == 'DIMENSION 1':
                    combination_names.append(f'{ptav.name}"')
                elif ptav.attribute_id.name == 'GRADE':
                    grade_names.append(f'{ptav.name}')
                elif ptav.attribute_id.name == 'SHAPE':
                    shape_names.append(f'{ptav.name}')
                else:
                    combination_names.append(f"{ptav.name}")
            combination_names.insert(1, x_combination_name)
            combination_name = " ".join(grade_names + shape_names + combination_names)
            return combination_name
        elif 'STRIP' in product_template_attribute_values_names:
            x_combination = []
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name in ['DIMENSION 1', 'DIMENSION 2', 'LENGTH']):
                if ptav.attribute_id.name == 'DIMENSION 1':
                    x_combination.insert(0, f'{ptav.name}"')
                if ptav.attribute_id.name == 'DIMENSION 2':
                    x_combination.insert(1, f'{ptav.name}"')
                if ptav.attribute_id.name == 'LENGTH':
                    x_combination.insert(2, f'{ptav.name}"')
            x_combination_name = "x".join(x_combination)
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name not in ['DIMENSION 1', 'DIMENSION 2', 'LENGTH']):
                if ptav.attribute_id.name == 'GAUGE':
                    combination_names.append(f"{ptav.name}GA")
                elif ptav.attribute_id.name == 'WIDTH':
                    combination_names.append(f'{ptav.name}"')
                else:
                    combination_names.append(f"{ptav.name}")
            combination_names.insert(1, x_combination_name)
            combination_name = " ".join(combination_names)
            return combination_name
        elif 'GRATING' in product_template_attribute_values_names:
            x_combination = []
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name in ['DIMENSION 1', 'THICKNESS', 'DIMENSION 2',
                                                                        'LENGTH']):
                if ptav.attribute_id.name == 'DIMENSION 1':
                    x_combination.insert(0, f'{ptav.name}"')
                if ptav.attribute_id.name == 'THICKNESS':
                    x_combination.insert(1, f'{ptav.name}"')
                if ptav.attribute_id.name == 'DIMENSION 2':
                    x_combination.insert(2, f'{ptav.name}"')
                if ptav.attribute_id.name == 'LENGTH':
                    x_combination.insert(3, f'{ptav.name}"')
            x_combination_name = "x".join(x_combination)
            for ptav in product_template_attribute_values.filtered(
                    lambda x: x.name != '/' and x.attribute_id.name not in ['DIMENSION 1', 'THICKNESS', 'DIMENSION 2',
                                                                            'LENGTH']):
                if ptav.attribute_id.name == 'GAUGE':
                    combination_names.append(f"{ptav.name}GA")
                elif ptav.attribute_id.name == 'WIDTH':
                    combination_names.append(f'{ptav.name}"')
                else:
                    combination_names.append(f"{ptav.name}")
            combination_names.insert(1, x_combination_name)
            combination_name = " ".join(combination_names)
            return combination_name
        else:
            for ptav in product_template_attribute_values.filtered(lambda x: x.name != '/'):
                if ptav.attribute_id.name == 'GAUGE':
                    combination_names.append(f"{ptav.name}GA")
                elif ptav.attribute_id.name == 'WIDTH':
                    combination_names.append(f'{ptav.name}"')
                elif ptav.attribute_id.name == 'LENGTH':
                    combination_names.append(f'{ptav.name}"')
                elif ptav.attribute_id.name == 'DIMENSION 1':
                    combination_names.append(f'{ptav.name}"')
                elif ptav.attribute_id.name == 'DIMENSION 2':
                    combination_names.append(f'{ptav.name}"')
                else:
                    combination_names.append(f"{ptav.name}")
            combination_name = " ".join(combination_names)
            return combination_name
        # return ", ".join([ptav.name for ptav in self._without_no_variant_attributes()._filter_single_value_lines()])
