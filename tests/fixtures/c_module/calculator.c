/* C fixture: simple module with functions, a struct, and includes */
#include <stdio.h>
#include "utils.h"

int add(int a, int b) {
    return a + b;
}

int subtract(int a, int b) {
    return a - b;
}

void calculate(int x, int y) {
    int sum = add(x, y);
    int diff = subtract(x, y);
    printf("%d,%d", sum, diff);
}

struct Calculator {
    int value;
};

int compute(struct Calculator *c, int a) {
    return add(c->value, a);
}
