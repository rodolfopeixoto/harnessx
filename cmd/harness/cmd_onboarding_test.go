// SPDX-License-Identifier: MIT

package main

import (
	"bufio"
	"bytes"
	"context"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestIndexNLFindsNewline(t *testing.T) {
	cases := map[string]int{
		"hello\nworld": 5,
		"single line":  -1,
		"win\r\nstyle": 3,
		"trailing\n":   8,
	}
	for in, want := range cases {
		if got := indexNL(in); got != want {
			t.Errorf("indexNL(%q)=%d want %d", in, got, want)
		}
	}
}

func TestTrimToWidthTruncatesWithEllipsis(t *testing.T) {
	if got := trimToWidth("hello world", 5); got != "hello…" {
		t.Errorf("trimToWidth wrong: %q", got)
	}
	if got := trimToWidth("short", 10); got != "short" {
		t.Errorf("short should pass through: %q", got)
	}
}

func TestRenderOnboardingPrintsAllSections(t *testing.T) {
	var buf bytes.Buffer
	r := onboardingResult{
		HarnessV:  "v0.143.0",
		Suggested: "claude",
		Tools: []checkedTool{
			{toolCheck: toolCheck{name: "git", purpose: "vcs", installHint: "brew install git"}, found: true, version: "git 2.45"},
			{toolCheck: toolCheck{name: "rg", purpose: "scan", installHint: "brew install ripgrep"}, found: false},
		},
		Adapters: []checkedTool{
			{toolCheck: toolCheck{name: "claude", purpose: "anthropic", installHint: "..."}, found: true, version: "2.1"},
		},
	}
	renderOnboarding(&buf, r)
	for _, want := range []string{
		"harness onboarding",
		"v0.143.0",
		"system tools",
		"git",
		"rg",
		"agent adapters",
		"claude",
		"next steps",
		"harness use claude",
	} {
		if !strings.Contains(buf.String(), want) {
			t.Errorf("missing %q\n%s", want, buf.String())
		}
	}
}

func TestRenderOnboardingFlagsNoAgentInstalled(t *testing.T) {
	var buf bytes.Buffer
	renderOnboarding(&buf, onboardingResult{HarnessV: "v0", Suggested: "", Adapters: nil})
	if !strings.Contains(buf.String(), "no agent CLI on PATH") {
		t.Errorf("missing no-agent warning: %s", buf.String())
	}
}

func TestPickSuggestedAdapterPrefersCheapest(t *testing.T) {
	// Wave 26 reversed the preference: when several adapters are
	// installed, suggest the cheapest available (ollama → kimi →
	// gemini → codex → claude). User explicitly promotes via
	// `harness use <id>` when they want the stronger model.
	a := []checkedTool{
		{toolCheck: toolCheck{name: "claude"}, found: true},
		{toolCheck: toolCheck{name: "antigravity"}, found: true},
	}
	if got := pickSuggestedAdapter(a, t.TempDir()); got != "antigravity" {
		t.Errorf("want antigravity (cheaper), got %q", got)
	}
}

func TestPickSuggestedAdapterFallsBackToFirstFound(t *testing.T) {
	a := []checkedTool{
		{toolCheck: toolCheck{name: "unknown-x"}, found: true},
	}
	if got := pickSuggestedAdapter(a, t.TempDir()); got != "unknown-x" {
		t.Errorf("fallback wrong: %q", got)
	}
}

func TestRenderRoutesYAMLEmitsTaskMapping(t *testing.T) {
	picks := map[string]string{
		"planning":       "antigravity",
		"implementation": "claude",
		"cheap_review":   "kimi",
	}
	got := renderRoutesYAML(picks, []string{"claude", "antigravity", "kimi"})
	for _, want := range []string{
		"routes:",
		"planning:",
		"primary: antigravity",
		"implementation:",
		"primary: claude",
		"cheap_review:",
		"primary: kimi",
		"fallback: [antigravity, kimi]",
	} {
		if !strings.Contains(got, want) {
			t.Errorf("missing %q in routes yaml:\n%s", want, got)
		}
	}
}

func TestInstalledAdapterIDsFiltersFound(t *testing.T) {
	in := []checkedTool{
		{toolCheck: toolCheck{name: "claude"}, found: true},
		{toolCheck: toolCheck{name: "codex"}, found: false},
		{toolCheck: toolCheck{name: "kimi"}, found: true},
	}
	got := installedAdapterIDs(in)
	if len(got) != 2 || got[0] != "claude" || got[1] != "kimi" {
		t.Errorf("filter wrong: %v", got)
	}
}

func TestDetectDockerStackProbes(t *testing.T) {
	dir := t.TempDir()
	if got := detectDockerStack(dir); got != "" {
		t.Errorf("empty dir should return '', got %q", got)
	}
	if err := os.WriteFile(filepath.Join(dir, "go.mod"), []byte(""), 0o644); err != nil {
		t.Fatal(err)
	}
	if got := detectDockerStack(dir); got != "go" {
		t.Errorf("want go, got %q", got)
	}
}

func TestRenderDockerScaffoldGo(t *testing.T) {
	df, compose := renderDockerScaffold("go")
	if !strings.Contains(df, "FROM golang") {
		t.Errorf("go dockerfile missing FROM golang: %s", df)
	}
	if !strings.Contains(compose, "mem_limit: 2g") {
		t.Errorf("compose missing mem_limit: %s", compose)
	}
	if !strings.Contains(compose, "8080:8080") {
		t.Errorf("go compose port wrong: %s", compose)
	}
}

func TestRenderDockerScaffoldPython(t *testing.T) {
	df, compose := renderDockerScaffold("python")
	if !strings.Contains(df, "python:3.12") {
		t.Errorf("python dockerfile wrong: %s", df)
	}
	if !strings.Contains(compose, "8000:8000") {
		t.Errorf("python port wrong: %s", compose)
	}
}

func TestRenderDockerScaffoldNode(t *testing.T) {
	df, compose := renderDockerScaffold("node")
	if !strings.Contains(df, "node:20-alpine") {
		t.Errorf("node dockerfile wrong: %s", df)
	}
	if !strings.Contains(compose, "3000:3000") {
		t.Errorf("node port wrong: %s", compose)
	}
}

func TestRenderDockerScaffoldUnknownReturnsEmpty(t *testing.T) {
	df, compose := renderDockerScaffold("rust")
	if df != "" || compose != "" {
		t.Errorf("unknown stack should return empty pair, got df=%q compose=%q", df, compose)
	}
}

func TestTrimAndLowerStripsSpaceAndCase(t *testing.T) {
	cases := map[string]string{
		"  Y  ":  "y",
		"NO":     "no",
		"":       "",
		"  yes ": "yes",
	}
	for in, want := range cases {
		if got := trimAndLower(in); got != want {
			t.Errorf("trimAndLower(%q)=%q want %q", in, got, want)
		}
	}
}

func TestAskYesNoDefaults(t *testing.T) {
	out := &bytes.Buffer{}
	if !askYesNo(strings.NewReader("\n"), out, "yes default?", true) {
		t.Error("empty answer should accept default true")
	}
	if askYesNo(strings.NewReader("\n"), out, "no default?", false) {
		t.Error("empty answer should accept default false")
	}
}

func TestAskYesNoExplicit(t *testing.T) {
	out := &bytes.Buffer{}
	if !askYesNo(strings.NewReader("y\n"), out, "?", false) {
		t.Error("explicit y should be true")
	}
	if !askYesNo(strings.NewReader("YES\n"), out, "?", false) {
		t.Error("YES should be true")
	}
	if askYesNo(strings.NewReader("n\n"), out, "?", true) {
		t.Error("explicit n should be false")
	}
	if !askYesNo(strings.NewReader("1\n"), out, "?", false) {
		t.Error("1 should be true")
	}
	if askYesNo(strings.NewReader("0\n"), out, "?", true) {
		t.Error("0 should be false")
	}
	if !askYesNo(strings.NewReader("ok\n"), out, "?", false) {
		t.Error("ok should be true")
	}
}

func TestAskChoiceParsesNumber(t *testing.T) {
	out := &bytes.Buffer{}
	idx, err := askChoice(strings.NewReader("2\n"), out, "pick:", []string{"a", "b", "c"}, 0)
	if err != nil {
		t.Fatal(err)
	}
	if idx != 1 {
		t.Errorf("want index 1 (b), got %d", idx)
	}
}

func TestAskChoiceEmptyUsesDefault(t *testing.T) {
	out := &bytes.Buffer{}
	idx, _ := askChoice(strings.NewReader("\n"), out, "pick:", []string{"a", "b", "c"}, 2)
	if idx != 2 {
		t.Errorf("want default 2, got %d", idx)
	}
}

func TestAskChoiceInvalidFallsBackToDefault(t *testing.T) {
	out := &bytes.Buffer{}
	idx, _ := askChoice(strings.NewReader("99\n"), out, "pick:", []string{"a", "b"}, 0)
	if idx != 0 {
		t.Errorf("want default 0, got %d", idx)
	}
	if !strings.Contains(out.String(), "invalid choice") {
		t.Errorf("missing invalid-choice warn: %s", out.String())
	}
}

func TestAskChoiceEmptyOptionsErrors(t *testing.T) {
	_, err := askChoice(strings.NewReader("1\n"), &bytes.Buffer{}, "x", nil, 0)
	if err == nil {
		t.Fatal("want error for empty options")
	}
}

func TestAskLineDefaultWhenBlank(t *testing.T) {
	got, ok := askLine(strings.NewReader("\n"), &bytes.Buffer{}, "dir", "./default")
	if !ok || got != "./default" {
		t.Errorf("default not used: %q ok=%v", got, ok)
	}
}

func TestAskLineUsesAnswer(t *testing.T) {
	got, _ := askLine(strings.NewReader("./custom\n"), &bytes.Buffer{}, "dir", "./default")
	if got != "./custom" {
		t.Errorf("want ./custom, got %q", got)
	}
}

func TestPickSuggestedAdapterEmptyWhenNoneFound(t *testing.T) {
	a := []checkedTool{
		{toolCheck: toolCheck{name: "claude"}, found: false},
	}
	if got := pickSuggestedAdapter(a, t.TempDir()); got != "" {
		t.Errorf("want empty, got %q", got)
	}
}

func fakeLookPath(bins ...string) func(string) (string, error) {
	have := map[string]bool{}
	for _, b := range bins {
		have[b] = true
	}
	return func(name string) (string, error) {
		if have[name] {
			return "/usr/bin/" + name, nil
		}
		return "", errors.New("not found")
	}
}

func TestOnboardingToolsForOS_DarwinUsesBrew(t *testing.T) {
	tools := onboardingToolsForOS("darwin", fakeLookPath("brew"))
	byName := map[string]toolCheck{}
	for _, tc := range tools {
		byName[tc.name] = tc
	}
	if got := byName["rg"].installHint; got != "brew install ripgrep" {
		t.Errorf("darwin rg hint = %q, want brew install ripgrep", got)
	}
	if got := strings.Join(byName["uv"].installCmd, " "); got != "brew install uv" {
		t.Errorf("darwin uv cmd = %q, want brew install uv", got)
	}
}

func TestOnboardingToolsForOS_LinuxPackageManagers(t *testing.T) {
	cases := []struct {
		name     string
		bins     []string
		wantRG   string
		wantNode string
		wantUV   string
	}{
		{
			name:     "apt",
			bins:     []string{"apt-get"},
			wantRG:   "sudo apt-get install -y ripgrep",
			wantNode: "sudo apt-get install -y nodejs",
			wantUV:   "https://docs.astral.sh/uv/getting-started/installation/",
		},
		{
			name:     "dnf",
			bins:     []string{"dnf"},
			wantRG:   "sudo dnf install -y ripgrep",
			wantNode: "sudo dnf install -y nodejs",
			wantUV:   "https://docs.astral.sh/uv/getting-started/installation/",
		},
		{
			name:     "pacman",
			bins:     []string{"pacman"},
			wantRG:   "sudo pacman -S --noconfirm ripgrep",
			wantNode: "sudo pacman -S --noconfirm nodejs",
			wantUV:   "sudo pacman -S --noconfirm uv",
		},
		{
			name:     "no_manager_fallback",
			bins:     nil,
			wantRG:   "install rg via your Linux package manager",
			wantNode: "install node via your Linux package manager",
			wantUV:   "https://docs.astral.sh/uv/getting-started/installation/",
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			tools := onboardingToolsForOS("linux", fakeLookPath(tc.bins...))
			byName := map[string]toolCheck{}
			for _, item := range tools {
				byName[item.name] = item
				if strings.Contains(item.installHint, "brew") {
					t.Errorf("linux %s tool %s unexpectedly suggests brew: %q", tc.name, item.name, item.installHint)
				}
			}
			if got := byName["rg"].installHint; got != tc.wantRG {
				t.Errorf("rg hint = %q, want %q", got, tc.wantRG)
			}
			if got := byName["node"].installHint; got != tc.wantNode {
				t.Errorf("node hint = %q, want %q", got, tc.wantNode)
			}
			if got := byName["uv"].installHint; got != tc.wantUV {
				t.Errorf("uv hint = %q, want %q", got, tc.wantUV)
			}
		})
	}
}

func TestOfferMissingToolInstalls_LinuxAptRunsAptAndNeverBrew(t *testing.T) {
	tools := onboardingToolsForOS("linux", fakeLookPath("apt-get", "sudo"))
	checked := []checkedTool{}
	for _, tc := range tools {
		if tc.name == "rg" || tc.name == "uv" {
			checked = append(checked, checkedTool{toolCheck: tc, found: false})
		}
	}

	var executed [][]string
	var out bytes.Buffer
	offerMissingToolInstallsWith(
		context.Background(),
		bufio.NewReader(strings.NewReader("y\n")),
		&out,
		checked,
		"linux",
		fakeLookPath("apt-get", "sudo"),
		func(_ context.Context, _ io.Writer, args []string) error {
			executed = append(executed, append([]string(nil), args...))
			return nil
		},
	)

	if len(executed) != 1 {
		t.Fatalf("expected 1 executed install (rg only), got %v", executed)
	}
	if got := strings.Join(executed[0], " "); got != "sudo apt-get install -y ripgrep" {
		t.Errorf("executed cmd = %q, want sudo apt-get install -y ripgrep", got)
	}
	if !strings.Contains(out.String(), "uv missing — install manually:") {
		t.Errorf("expected manual guidance for uv, got:\n%s", out.String())
	}
	if strings.Contains(out.String(), "brew ") {
		t.Errorf("linux output should not mention brew:\n%s", out.String())
	}
}

func TestOfferMissingToolInstalls_LinuxWithoutSudoDropsSudo(t *testing.T) {
	tools := onboardingToolsForOS("linux", fakeLookPath("apt-get"))
	var rg toolCheck
	for _, tc := range tools {
		if tc.name == "rg" {
			rg = tc
		}
	}
	var executed [][]string
	offerMissingToolInstallsWith(
		context.Background(),
		bufio.NewReader(strings.NewReader("y\n")),
		&bytes.Buffer{},
		[]checkedTool{{toolCheck: rg, found: false}},
		"linux",
		fakeLookPath("apt-get"),
		func(_ context.Context, _ io.Writer, args []string) error {
			executed = append(executed, append([]string(nil), args...))
			return nil
		},
	)
	if len(executed) != 1 || strings.Join(executed[0], " ") != "apt-get install -y ripgrep" {
		t.Errorf("expected apt-get without sudo, got %v", executed)
	}
}

func TestOfferMissingToolInstalls_LinuxBlocksBrewHint(t *testing.T) {
	var executed [][]string
	var out bytes.Buffer
	offerMissingToolInstallsWith(
		context.Background(),
		bufio.NewReader(strings.NewReader("y\n")),
		&out,
		[]checkedTool{{toolCheck: toolCheck{name: "jq", installHint: "brew install jq", installCmd: []string{"brew", "install", "jq"}}, found: false}},
		"linux",
		fakeLookPath("brew"),
		func(_ context.Context, _ io.Writer, args []string) error {
			executed = append(executed, args)
			return nil
		},
	)
	if len(executed) != 0 {
		t.Errorf("linux must never execute brew, got %v", executed)
	}
	if !strings.Contains(out.String(), "install manually:") {
		t.Errorf("expected manual fallback output, got:\n%s", out.String())
	}
}

func TestOfferMissingToolInstalls_DarwinRunsBrew(t *testing.T) {
	tools := onboardingToolsForOS("darwin", fakeLookPath("brew"))
	var jq toolCheck
	for _, tc := range tools {
		if tc.name == "jq" {
			jq = tc
		}
	}
	var executed [][]string
	var out bytes.Buffer
	offerMissingToolInstallsWith(
		context.Background(),
		bufio.NewReader(strings.NewReader("y\n")),
		&out,
		[]checkedTool{{toolCheck: jq, found: false}},
		"darwin",
		fakeLookPath("brew"),
		func(_ context.Context, _ io.Writer, args []string) error {
			executed = append(executed, append([]string(nil), args...))
			return nil
		},
	)
	if len(executed) != 1 || strings.Join(executed[0], " ") != "brew install jq" {
		t.Errorf("darwin expected brew install jq, got %v", executed)
	}
	if !strings.Contains(out.String(), "installed jq") {
		t.Errorf("missing installed confirmation:\n%s", out.String())
	}
}
