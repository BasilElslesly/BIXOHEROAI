"""Expose calculator tests to the project's unit-test discovery."""

from apps.calculator.test_calculator import (
    TestCalculatorOperations,
    TestCalculatorCLI,
)

__all__ = ["TestCalculatorOperations", "TestCalculatorCLI"]
