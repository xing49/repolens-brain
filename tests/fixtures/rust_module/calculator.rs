// Rust fixture: simple module with functions and a struct
use std::fmt::Display;

pub fn add(a: i32, b: i32) -> i32 {
    a + b
}

pub fn subtract(a: i32, b: i32) -> i32 {
    a - b
}

pub fn calculate(x: i32, y: i32) -> String {
    let sum = add(x, y);
    let diff = subtract(x, y);
    format!("{sum},{diff}")
}

pub struct Calculator {
    pub name: String,
}

impl Calculator {
    pub fn new(name: String) -> Self {
        Self { name }
    }

    pub fn compute(&self, a: i32, b: i32) -> i32 {
        add(a, b)
    }
}
