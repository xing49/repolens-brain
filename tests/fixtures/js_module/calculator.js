// JavaScript fixture: simple module with functions, a class, and imports
import { helper } from './utils';

export function add(a, b) {
    return a + b;
}

export function subtract(a, b) {
    return a - b;
}

export function calculate(x, y) {
    const sum = add(x, y);
    const diff = subtract(x, y);
    return helper(sum, diff);
}

export class Calculator {
    constructor(name) {
        this.name = name;
    }

    compute(a, b) {
        return add(a, b);
    }
}
