"""Simple module for parser testing."""


def add(a, b):
    return a + b


def subtract(a, b):
    return a - b


def calculate(operation, a, b):
    if operation == "add":
        return add(a, b)
    elif operation == "sub":
        return subtract(a, b)
    return None
