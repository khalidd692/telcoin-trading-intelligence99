import unittest

from invoice_generator import generate_invoice, generate_quote


class InvoiceQuoteContract(unittest.TestCase):
    def test_strict_amounts_and_preserved_html_contract(self):
        for generate, field, title, label in (
            (generate_invoice, "amount", "Invoice", "Amount"),
            (generate_quote, "value", "Quote", "Value"),
        ):
            with self.subTest(field=field):
                self.assertEqual(
                    generate({field: 120.5}),
                    f"<html><body><h1>{title}</h1><p>{label}: 120.50</p></body></html>".encode(),
                )
                self.assertIn(f"{label}: 0.00".encode(), generate({}))
                with self.assertRaises(ValueError):
                    generate(None)
            for value in (True, False, float("nan"), float("inf"), -float("inf"),
                          "100", None, -1, 10**400):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    generate({field: value})
