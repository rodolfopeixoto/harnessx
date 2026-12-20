// SPDX-License-Identifier: MIT

package version

import (
	"regexp"
	"testing"
)

// `make build` only overrides Version when a git tag is reachable, so the
// compiled-in default is what untagged builds report and must be semver.
func TestDefaultVersionIsSemver(t *testing.T) {
	if !regexp.MustCompile(`^v\d+\.\d+\.\d+$`).MatchString(Version) {
		t.Fatalf("Version = %q, want vMAJOR.MINOR.PATCH", Version)
	}
}
