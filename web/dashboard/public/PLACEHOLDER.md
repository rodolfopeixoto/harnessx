# Dashboard build placeholder

`web/dashboard/embed.go` embeds `dist/` with `//go:embed all:dist`, which
fails to compile when the directory is empty. This file keeps `dist/`
non-empty in a fresh clone, so `go build` and `go test ./...` work
without running the React build first.

Vite copies `public/` into `dist/` on every build, so this file survives
`npm run build` unchanged and the working tree stays clean.
