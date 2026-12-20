// SPDX-License-Identifier: MIT

package webdashboard

import (
	"io/fs"
	"testing"
)

func TestFSAlwaysShipsPlaceholder(t *testing.T) {
	if _, err := fs.Stat(FS(), "PLACEHOLDER.md"); err != nil {
		t.Fatalf("PLACEHOLDER.md must be embedded with or without a React build: %v", err)
	}
}

func TestHasIndexMatchesEmbeddedBuild(t *testing.T) {
	_, err := fs.Stat(FS(), "index.html")
	if HasIndex() != (err == nil) {
		t.Fatalf("HasIndex() = %v, index.html present = %v", HasIndex(), err == nil)
	}
}
