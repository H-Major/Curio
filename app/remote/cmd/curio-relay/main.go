// Command curio-relay runs the public site or sends a local maintenance command.
package main

import (
    "curio/remote/internal/relay"
    "curio/remote/internal/site"
)

func main() { site.Main(relay.New) }
