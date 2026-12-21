// SPDX-License-Identifier: MIT

package yaml

import (
	"path/filepath"
	"testing"
)

// The catalog and the e2e scripts copy templates/agents/*.yaml into
// projects; a file that does not parse is silently missing there.
func TestRepoAgentTemplatesLoad(t *testing.T) {
	paths, err := filepath.Glob(filepath.Join("..", "..", "..", "templates", "agents", "*.yaml"))
	if err != nil {
		t.Fatal(err)
	}
	if len(paths) == 0 {
		t.Fatal("no templates/agents/*.yaml found")
	}
	for _, p := range paths {
		if _, err := Load(p); err != nil {
			t.Errorf("%s: %v", filepath.Base(p), err)
		}
	}
}
