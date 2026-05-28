// Go fixture: simple package with functions and a struct method
package calculator

import "fmt"

// Add returns the sum of two integers.
func Add(a, b int) int {
	return a + b
}

// Subtract returns the difference of two integers.
func Subtract(a, b int) int {
	return a - b
}

// Calculate performs both operations and prints results.
func Calculate(x, y int) {
	sum := Add(x, y)
	diff := Subtract(x, y)
	fmt.Println(sum, diff)
}

// Calculator holds a name.
type Calculator struct {
	Name string
}

// Compute performs addition using Calculator.
func (c *Calculator) Compute(a, b int) int {
	return Add(a, b)
}
