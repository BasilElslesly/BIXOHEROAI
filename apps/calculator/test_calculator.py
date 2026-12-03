"""Unit tests for the calculator application."""

import unittest

try:
    from .calculator import (
        add,
        subtract,
        multiply,
        divide,
        parse_number,
        run_calculator,
    )
except ImportError:  # pragma: no cover - direct script execution
    from calculator import (  # type: ignore
        add,
        subtract,
        multiply,
        divide,
        parse_number,
        run_calculator,
    )


class TestCalculatorOperations(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(2, 3), 5)
        self.assertEqual(add(-2, 3), 1)
        self.assertEqual(add(2, -3), -1)
        self.assertEqual(add(-2.5, -1.5), -4.0)

    def test_subtract(self):
        self.assertEqual(subtract(5, 3), 2)
        self.assertEqual(subtract(-5, 3), -8)
        self.assertEqual(subtract(5, -3), 8)
        self.assertEqual(subtract(2.5, 1.25), 1.25)

    def test_multiply(self):
        self.assertEqual(multiply(2, 3), 6)
        self.assertEqual(multiply(-2, 3), -6)
        self.assertEqual(multiply(2, -3), -6)
        self.assertEqual(multiply(-2.0, -3.0), 6.0)

    def test_multiply_by_zero(self):
        self.assertEqual(multiply(0, 5), 0)
        self.assertEqual(multiply(5, 0), 0)


    def test_divide(self):
        self.assertEqual(divide(6, 3), 2.0)
        self.assertEqual(divide(-6, 3), -2.0)
        self.assertEqual(divide(6, -3), -2.0)
        self.assertEqual(divide(5.0, 2.0), 2.5)

    def test_divide_by_zero(self):
        with self.assertRaises(ValueError):
            divide(1, 0)
        with self.assertRaises(ValueError):
            divide(1.0, 0.0)

    def test_parse_number(self):
        self.assertEqual(parse_number("42"), 42)
        self.assertEqual(parse_number(" 3.14 "), 3.14)
        self.assertEqual(parse_number(-7), -7)
        self.assertEqual(parse_number(-2.5), -2.5)

    def test_invalid_number(self):
        with self.assertRaises(ValueError):
            parse_number("not a number")
        with self.assertRaises(ValueError):
            parse_number("")
        with self.assertRaises(ValueError):
            parse_number(None)

    def test_non_numeric_operands(self):
        for operation in (add, subtract, multiply, divide):
            with self.assertRaises(TypeError):
                operation("a", 1)
            with self.assertRaises(TypeError):
                operation(1, "b")


class TestCalculatorCLI(unittest.TestCase):
    def _run(self, inputs):
        iterator = iter(inputs)
        outputs = []

        def input_func(_prompt):
            return next(iterator)

        run_calculator(input_func=input_func, output_func=outputs.append)
        return outputs

    def test_addition_flow(self):
        outputs = self._run(["1", "2", "3", "q"])
        self.assertTrue(any("الناتج: 5" in line for line in outputs))

    def test_negative_and_decimal_flow(self):
        outputs = self._run(["2", "-4.5", "1.5", "q"])
        self.assertTrue(any("الناتج: -6.0" in line for line in outputs))

    def test_division_by_zero_flow(self):
        outputs = self._run(["4", "10", "0", "q"])
        self.assertTrue(
            any("خطأ" in line and "صفر" in line for line in outputs)
        )

    def test_invalid_number_flow(self):
        outputs = self._run(["1", "abc", "q"])
        self.assertTrue(any("خطأ" in line for line in outputs))

    def test_invalid_operation_flow(self):
        outputs = self._run(["9", "q"])
        self.assertTrue(any("العملية غير صالحة" in line for line in outputs))

    def test_exit_keyword(self):
        outputs = self._run(["exit"])
        self.assertTrue(any("وداعًا" in line for line in outputs))

    def test_exit_arabic_keyword(self):
        outputs = self._run(["خروج"])
        self.assertTrue(any("وداعًا" in line for line in outputs))

    def test_exit_number_five(self):
        outputs = self._run(["5"])
        self.assertTrue(any("وداعًا" in line for line in outputs))
