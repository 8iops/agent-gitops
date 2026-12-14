package main

import (
	"fmt"
	"os"

	"github.com/8iops/agent-gitops/runtime/8i/internal/portrait"
)

func main() {
	if len(os.Args) != 2 {
		os.Exit(2)
	}
	fmt.Print(portrait.SVG(os.Args[1]))
}
