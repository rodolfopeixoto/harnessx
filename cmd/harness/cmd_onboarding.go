// SPDX-License-Identifier: MIT

package main

import (
	"bufio"
	"context"
	"fmt"
	"io"
	"os"
	"os/exec"
	"runtime"
	"strings"

	"github.com/spf13/cobra"

	"github.com/ropeixoto/harnessx/internal/app/agentcmd"
	"github.com/ropeixoto/harnessx/internal/ui"
	"github.com/ropeixoto/harnessx/internal/version"
)

func newOnboardingCmd() *cobra.Command {
	var interactive bool
	c := &cobra.Command{
		Use:   "onboarding",
		Short: "Detect installed agent CLIs + dev tools and print next-step recipe",
		RunE: func(cmd *cobra.Command, _ []string) error {
			dir, err := cwd()
			if err != nil {
				return err
			}
			if interactive {
				return runOnboardingInteractive(cmd.Context(), cmd.InOrStdin(), cmd.OutOrStdout(), dir)
			}
			return runOnboarding(cmd.Context(), cmd.OutOrStdout(), dir)
		},
	}
	c.Flags().BoolVar(&interactive, "interactive", false, "prompt to pin a suggested adapter and run setup actions")
	return c
}

func runOnboardingInteractive(ctx context.Context, in io.Reader, out io.Writer, root string) error {
	r := gatherOnboarding(ctx, root)
	renderOnboarding(out, r)
	reader := bufio.NewReader(in)

	offerMissingToolInstalls(ctx, reader, out, r.Tools)
	if pinErr := offerAdapterPin(ctx, reader, out, root, r.Adapters); pinErr != nil {
		return pinErr
	}
	offerMultiAdapterRoutes(reader, out, root, r.Adapters)
	offerBackupQuickstart(ctx, reader, out, root)
	offerScaffold(ctx, reader, out)
	offerCiInstallMissing(ctx, reader, out, root)
	offerMCPSetup(ctx, reader, out, root)
	offerDockerSetup(reader, out, root)
	fmt.Fprintln(out, "\n"+ui.Heading.Render("setup done")+" — open a chat with "+ui.Accent.Render("harness chat --auto-gate"))
	return nil
}

func runHarnessSubcommand(ctx context.Context, out io.Writer, dir string, args ...string) error {
	bin, err := os.Executable()
	if err != nil {
		return err
	}
	cmd := exec.CommandContext(ctx, bin, args...)
	cmd.Dir = dir
	cmd.Stdout = out
	cmd.Stderr = out
	return cmd.Run()
}

type toolCheck struct {
	name        string
	binary      string
	purpose     string
	installHint string
	installCmd  []string
}

type onboardingToolSpec struct {
	name       string
	binary     string
	purpose    string
	brewPkg    string
	aptPkg     string
	dnfPkg     string
	pacmanPkg  string
	manualHint string
}

var onboardingToolSpecs = []onboardingToolSpec{
	{name: "git", binary: "git", purpose: "version control (required)", brewPkg: "git", aptPkg: "git", dnfPkg: "git", pacmanPkg: "git"},
	{name: "python3", binary: "python3", purpose: "python scaffolds + venv", brewPkg: "python", aptPkg: "python3", dnfPkg: "python3", pacmanPkg: "python"},
	{name: "node", binary: "node", purpose: "react/typescript scaffolds", brewPkg: "node", aptPkg: "nodejs", dnfPkg: "nodejs", pacmanPkg: "nodejs"},
	{name: "uv", binary: "uv", purpose: "python dep installer (used by --with-deps)", brewPkg: "uv", pacmanPkg: "uv", manualHint: "https://docs.astral.sh/uv/getting-started/installation/"},
	{name: "rg", binary: "rg", purpose: "secrets_scan + context provider", brewPkg: "ripgrep", aptPkg: "ripgrep", dnfPkg: "ripgrep", pacmanPkg: "ripgrep"},
	{name: "jq", binary: "jq", purpose: "tutorial curl examples", brewPkg: "jq", aptPkg: "jq", dnfPkg: "jq", pacmanPkg: "jq"},
	{name: "rclone", binary: "rclone", purpose: "harness backup snapshot", brewPkg: "rclone", aptPkg: "rclone", dnfPkg: "rclone", pacmanPkg: "rclone"},
}

func onboardingTools() []toolCheck {
	return onboardingToolsForOS(runtime.GOOS, exec.LookPath)
}

func detectSystemPackageManager(goos string, lookPath func(string) (string, error)) string {
	if goos == "darwin" {
		return "brew"
	}
	if goos != "linux" || lookPath == nil {
		return ""
	}
	for _, mgr := range []string{"apt-get", "dnf", "pacman"} {
		if _, err := lookPath(mgr); err == nil {
			return mgr
		}
	}
	return ""
}

func resolveToolInstall(spec onboardingToolSpec, goos, pkgMgr string) (string, []string) {
	switch pkgMgr {
	case "brew":
		if spec.brewPkg != "" {
			cmd := []string{"brew", "install", spec.brewPkg}
			return strings.Join(cmd, " "), cmd
		}
	case "apt-get":
		if spec.aptPkg != "" {
			cmd := []string{"sudo", "apt-get", "install", "-y", spec.aptPkg}
			return strings.Join(cmd, " "), cmd
		}
	case "dnf":
		if spec.dnfPkg != "" {
			cmd := []string{"sudo", "dnf", "install", "-y", spec.dnfPkg}
			return strings.Join(cmd, " "), cmd
		}
	case "pacman":
		if spec.pacmanPkg != "" {
			cmd := []string{"sudo", "pacman", "-S", "--noconfirm", spec.pacmanPkg}
			return strings.Join(cmd, " "), cmd
		}
	}
	if spec.manualHint != "" {
		return spec.manualHint, nil
	}
	if goos == "linux" {
		return fmt.Sprintf("install %s via your Linux package manager", spec.name), nil
	}
	return fmt.Sprintf("install %s via your system package manager", spec.name), nil
}

func onboardingToolsForOS(goos string, lookPath func(string) (string, error)) []toolCheck {
	pkgMgr := detectSystemPackageManager(goos, lookPath)
	tools := make([]toolCheck, 0, len(onboardingToolSpecs))
	for _, spec := range onboardingToolSpecs {
		hint, cmd := resolveToolInstall(spec, goos, pkgMgr)
		tools = append(tools, toolCheck{
			name:        spec.name,
			binary:      spec.binary,
			purpose:     spec.purpose,
			installHint: hint,
			installCmd:  cmd,
		})
	}
	return tools
}

var onboardingAdapters = []toolCheck{
	{name: "claude", binary: "claude", purpose: "Anthropic Claude Code CLI", installHint: "https://docs.claude.com/en/docs/claude-code"},
	{name: "codex", binary: "codex", purpose: "OpenAI Codex CLI", installHint: "https://github.com/openai/codex"},
	{name: "antigravity", binary: "antigravity", purpose: "Google Antigravity CLI (replaces Gemini CLI)", installHint: "https://antigravity.google/download"},
	{name: "kimi", binary: "kimi", purpose: "Moonshot Kimi CLI", installHint: "https://platform.moonshot.cn/"},
	{name: "ollama", binary: "ollama", purpose: "Local Ollama runtime", installHint: "https://ollama.com/"},
}

type onboardingResult struct {
	Tools     []checkedTool
	Adapters  []checkedTool
	HarnessV  string
	Suggested string
}

type checkedTool struct {
	toolCheck
	found   bool
	version string
}

func runOnboarding(ctx context.Context, out io.Writer, root string) error {
	result := gatherOnboarding(ctx, root)
	renderOnboarding(out, result)
	return nil
}

func gatherOnboarding(ctx context.Context, root string) onboardingResult {
	r := onboardingResult{HarnessV: version.Version}
	for _, t := range onboardingTools() {
		r.Tools = append(r.Tools, probeTool(ctx, t))
	}
	for _, t := range onboardingAdapters {
		r.Adapters = append(r.Adapters, probeTool(ctx, t))
	}
	r.Suggested = pickSuggestedAdapter(r.Adapters, root)
	return r
}

func probeTool(ctx context.Context, t toolCheck) checkedTool {
	c := checkedTool{toolCheck: t}
	path, err := exec.LookPath(t.binary)
	if err != nil || path == "" {
		return c
	}
	c.found = true
	if v := probeVersion(ctx, t.binary); v != "" {
		c.version = v
	}
	return c
}

func probeVersion(ctx context.Context, binary string) string {
	cmd := exec.CommandContext(ctx, binary, "--version")
	out, err := cmd.CombinedOutput()
	if err != nil {
		return ""
	}
	line := string(out)
	if idx := indexNL(line); idx > 0 {
		line = line[:idx]
	}
	return trimToWidth(line, 60)
}

func indexNL(s string) int {
	for i, r := range s {
		if r == '\n' || r == '\r' {
			return i
		}
	}
	return -1
}

func trimToWidth(s string, w int) string {
	if len(s) <= w {
		return s
	}
	return s[:w] + "…"
}

func pickSuggestedAdapter(adapters []checkedTool, root string) string {
	reg, _, err := agentcmd.LoadAll(root)
	if err == nil {
		ids := reg.IDs()
		for _, preferred := range []string{"ollama", "kimi", "antigravity", "codex", "claude"} {
			for _, id := range ids {
				if id == preferred {
					for _, a := range adapters {
						if a.name == preferred && a.found {
							return preferred
						}
					}
				}
			}
		}
	}
	for _, a := range adapters {
		if a.found {
			return a.name
		}
	}
	return ""
}

func renderOnboarding(out io.Writer, r onboardingResult) {
	fmt.Fprintln(out, ui.Heading.Render("harness onboarding"))
	fmt.Fprintf(out, "  %s harness   %s\n", ui.Muted.Render("·"), ui.Accent.Render(r.HarnessV))

	fmt.Fprintln(out, "\n"+ui.Heading.Render("system tools"))
	for _, t := range r.Tools {
		renderTool(out, t)
	}

	fmt.Fprintln(out, "\n"+ui.Heading.Render("agent adapters"))
	for _, t := range r.Adapters {
		renderTool(out, t)
	}

	fmt.Fprintln(out, "\n"+ui.Heading.Render("next steps"))
	if r.Suggested != "" {
		fmt.Fprintf(out, "  1. pin an agent:   %s\n", ui.Accent.Render("harness use "+r.Suggested))
	} else {
		fmt.Fprintf(out, "  1. %s no agent CLI on PATH — install one above to enable chat\n", ui.MarkWarn())
	}
	fmt.Fprintf(out, "  2. scaffold:        %s\n", ui.Accent.Render("harness new python-ecommerce ./my-api --yes --with-deps"))
	fmt.Fprintf(out, "  3. open chat:       %s\n", ui.Accent.Render("cd my-api && harness chat --auto-gate"))
	fmt.Fprintf(out, "  4. drive a feature: %s\n", ui.Muted.Render(`/drive add /healthz with pytest`))
	fmt.Fprintf(out, "  5. tutorial:        %s\n", ui.Muted.Render("docs/TUTORIAL-TODOIST.md"))
}

func renderTool(out io.Writer, c checkedTool) {
	mark := ui.MarkFail()
	if c.found {
		mark = ui.MarkSuccess()
	}
	line := fmt.Sprintf("  %s %-10s", mark, c.name)
	if c.found {
		line += "  " + ui.Muted.Render(c.version)
	} else {
		line += "  " + ui.Muted.Render(c.purpose+" — install: "+c.installHint)
	}
	fmt.Fprintln(out, line)
}
