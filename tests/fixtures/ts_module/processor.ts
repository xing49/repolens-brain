// TypeScript fixture: simple module with typed functions and a class
import { format } from './formatter';

export function add(a: number, b: number): number {
    return a + b;
}

export function subtract(a: number, b: number): number {
    return a - b;
}

export function process(values: number[]): string {
    const result = add(values[0], values[1]);
    return format(result);
}

export class Processor {
    private factor: number;

    constructor(factor: number) {
        this.factor = factor;
    }

    scale(value: number): number {
        return add(value, this.factor);
    }
}
