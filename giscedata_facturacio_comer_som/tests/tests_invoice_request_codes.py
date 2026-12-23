# -*- coding: utf-8 -*-
"""Database-free regression tests for request codes in invoice detail templates."""
from __future__ import absolute_import

import os
import unittest

from babel.messages.pofile import read_po
from lxml import html
from mako.lookup import TemplateLookup
from yamlns import namespace as ns


class TestsInvoiceRequestCodeTemplates(unittest.TestCase):
    def test_request_codes_inline_in_catalan_and_spanish_keep_amounts(self):
        addon_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        lookup = TemplateLookup(
            directories=[os.path.dirname(addon_path)], input_encoding="utf-8"
        )
        with open(os.path.join(addon_path, "i18n", "es_ES.po"), "rb") as source:
            spanish = read_po(source)

        def translate_spanish(text):
            return spanish[text].string if text in spanish and spanish[text].string else text

        lines = [
            dict(name=u"Drets d'accés", request_code="202612220003", price_subtotal=-113.29),
            dict(name=u"Drets d'accés", request_code="202612220009", price_subtotal=113.29),
            dict(name=u"Drets d'extensió", request_code=False, price_subtotal=99.90),
            dict(name=u"Altres", price_subtotal=9.04),
        ]
        data = ns(
            last_row="altres", header_multi=len(lines), number_of_columns=4,
            iva_column=False, bosocial_lines=[], altres_lines=lines,
            donatiu_lines=[], iese_lines=[], lloguer_lines=[], iva_lines=[], igic_lines=[],
            compl_lines=[], amount_total=108.94,
        )
        variants = [
            ("invoice_details_td_other_concepts", "id", "//tr"),
            ("invoice_details_other_concepts", "id_other", "//div[@class='detail_line']"),
        ]
        languages = [
            (lambda text: text, u"Codi sol·licitud"),
            (translate_spanish, u"Código de solicitud"),
        ]
        for component, argument, selector in variants:
            template = lookup.get_template(
                "/giscedata_facturacio_comer_som/report/components/{0}/{0}.mako".format(
                    component
                )
            )
            for translate, label in languages:
                context = {
                    argument: data, "_": translate,
                    "formatLang": lambda value, **kwargs: "{:.2f}".format(value),
                }
                output = template.render_unicode(**context)
                root = html.fromstring(u"<table>{}</table>".format(output))
                rows = root.xpath(selector)
                self.assertEqual(len(rows), len(lines))
                for row, line in zip(rows, lines):
                    text = u" ".join(row.text_content().split())
                    expected_name = line["name"]
                    if line.get("request_code"):
                        expected_name += u" - {} {}".format(label, line["request_code"])
                    self.assertIn(expected_name, text)
                    self.assertIn(u"{:.2f} €".format(line["price_subtotal"]), text)
                    if not line.get("request_code"):
                        self.assertNotIn(label, text)
                    if component == "invoice_details_td_other_concepts":
                        self.assertEqual(len(row.xpath("./td[@class='subtotal']")), 1)


if __name__ == "__main__":
    unittest.main()
