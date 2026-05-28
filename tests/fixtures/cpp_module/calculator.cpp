// C++ fixture: simple module with functions, a class, and includes
#include <iostream>
#include "utils.h"

int add(int a, int b) {
    return a + b;
}

int subtract(int a, int b) {
    return a - b;
}

int calculate(int x, int y) {
    int sum = add(x, y);
    int diff = subtract(x, y);
    return sum + diff;
}

class Calculator {
public:
    int value;

    Calculator(int v) : value(v) {}

    int compute(int a) {
        return add(value, a);
    }

    static int reset() {
        return 0;
    }
};
