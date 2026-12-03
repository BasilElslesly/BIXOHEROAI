"""A small command-line calculator.

The arithmetic helpers are intentionally separate from the interactive loop so
they can be imported and tested independently.
"""

from __future__ import annotations


class DivisionByZeroError(ValueError, ZeroDivisionError):
    """Raised when attempting to divide by zero."""


_NUMBER_TYPES = (int, float)


def _is_number(value):
    """Return True only for real int/float values, excluding bool."""
    return isinstance(value, _NUMBER_TYPES) and not isinstance(value, bool)


def add(left, right):
    """Return the sum of two numbers."""
    if not (_is_number(left) and _is_number(right)):
        raise TypeError("Both operands must be numbers.")
    return left + right


def subtract(left, right):
    """Return the difference of two numbers."""
    if not (_is_number(left) and _is_number(right)):
        raise TypeError("Both operands must be numbers.")
    return left - right


def multiply(left, right):
    """Return the product of two numbers."""
    if not (_is_number(left) and _is_number(right)):
        raise TypeError("Both operands must be numbers.")
    return left * right


def divide(left, right):
    """Return the quotient of two numbers."""
    if not (_is_number(left) and _is_number(right)):
        raise TypeError("Both operands must be numbers.")
    if right == 0:
        raise DivisionByZeroError("لا يمكن القسمة على صفر.")
    return left / right


def parse_number(value):
    """Convert a numeric string or supported number into int or float."""
    if _is_number(value):
        return value
    if not isinstance(value, str):
        raise ValueError("الرجاء إدخال رقم صحيح.")

    text = value.strip()
    if not text:
        raise ValueError("الرجاء إدخال رقم صحيح.")

    try:
        if any(marker in text.lower() for marker in (".", "e")):
            return float(text)
        return int(text)
    except ValueError as exc:
        raise ValueError(f"الرقم غير صالح: {text!r}") from exc


_OPERATION_ALIASES = {
    "1": "add",
    "add": "add",
    "+": "add",
    "addition": "add",
    "2": "subtract",
    "subtract": "subtract",
    "-": "subtract",
    "subtraction": "subtract",
    "3": "multiply",
    "multiply": "multiply",
    "*": "multiply",
    "x": "multiply",
    "multiplication": "multiply",
    "4": "divide",
    "divide": "divide",
    "/": "divide",
    "division": "divide",
}

_OPERATIONS = {
    "add": ("Add", add),
    "subtract": ("Subtract", subtract),
    "multiply": ("Multiply", multiply),
    "divide": ("Divide", divide),
}


def format_menu():
    """Return the operation list shown by the CLI."""
    return (
        "قائمة عمليات الحاسبة:\n"
        "1. جمع\n"
        "2. طرح\n"
        "3. ضرب\n"
        "4. قسمة\n"
        "5. خروج"
    )


def _operation_name(choice):
    if not isinstance(choice, str):
        return None
    return _OPERATION_ALIASES.get(choice.strip().lower())


def run_calculator(input_func=input, output_func=print):
    """Run the interactive calculator until the user enters q or exit."""
    output_func(format_menu())

    while True:
        choice_raw = input_func("اختر العملية (1-5، أو خروج): ")
        normalized_choice = "" if choice_raw is None else str(choice_raw).strip().lower()

        if normalized_choice in {"q", "quit", "exit", "خروج", "5"}:
            output_func("وداعًا.")
            return

        operation_key = _operation_name(choice_raw)
        if operation_key is None:
            output_func("العملية غير صالحة. الرجاء الاختيار من القائمة.")
            output_func(format_menu())
            continue

        _name, operation = _OPERATIONS[operation_key]

        try:
            left = parse_number(input_func("الرقم الأول: "))
            right = parse_number(input_func("الرقم الثاني: "))
            result = operation(left, right)
        except (TypeError, ValueError) as error:
            output_func(f"خطأ: {error}")
            continue

        output_func(f"الناتج: {result}")


def main():
    run_calculator()


if __name__ == "__main__":
    main()
