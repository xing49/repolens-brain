"""Class-based module for parser testing."""


class Shape:
    def area(self) -> float:
        return 0.0

    def perimeter(self) -> float:
        return 0.0


class Circle(Shape):
    def __init__(self, radius: float):
        self.radius = radius

    def area(self) -> float:
        import math
        return math.pi * self.radius ** 2

    def perimeter(self) -> float:
        import math
        return 2 * math.pi * self.radius
