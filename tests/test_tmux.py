from __future__ import annotations

import subprocess
import unittest

from codex_telegram_bridge.tmux import (
    AmbiguousTarget,
    ApprovalModalOpen,
    NotInterruptible,
    SessionUnavailable,
    TmuxClient,
)


class FakeRunner:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], dict[str, object]]] = []
        self.screen = "› Ask Codex to do anything"
        self.panes = "%7\tcodex\t123\tcodex\t0\n"
        self.missing = False

    def __call__(self, command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        self.calls.append((command, kwargs))
        action = command[3] if len(command) > 3 else ""
        if self.missing and action == "has-session":
            return subprocess.CompletedProcess(command, 1, "", "can't find session")
        if action == "list-panes":
            output = self.panes
        elif action == "display-message":
            output = "codex\t0\n"
        elif action == "capture-pane":
            output = self.screen
        else:
            output = ""
        return subprocess.CompletedProcess(command, 0, output, "")

    def actions(self, name: str) -> list[tuple[list[str], dict[str, object]]]:
        return [call for call in self.calls if len(call[0]) > 3 and call[0][3] == name]


class TmuxTests(unittest.TestCase):
    def setUp(self) -> None:
        self.runner = FakeRunner()
        self.tmux = TmuxClient("codex", "codex", runner=self.runner)

    def test_exact_target_selection(self) -> None:
        pane = self.tmux.resolve_pane()
        self.assertEqual(pane.pane_id, "%7")
        list_call = self.runner.actions("list-panes")[0][0]
        self.assertIn("=codex", list_call)

    def test_rejects_multiple_live_panes(self) -> None:
        self.runner.panes += "%8\tcodex\t124\tbash\t0\n"
        with self.assertRaises(AmbiguousTarget):
            self.tmux.resolve_pane()

    def test_safe_multiline_forwarding_uses_stdin_and_fixed_argv(self) -> None:
        prompt = "first line\n$(touch /tmp/should-not-run); `id`; --help"
        self.tmux.forward_text(prompt)
        load = self.runner.actions("load-buffer")[0]
        self.assertEqual(load[1].get("input"), prompt)
        self.assertNotIn(prompt, load[0])
        paste = self.runner.actions("paste-buffer")[0][0]
        self.assertEqual(paste[-1], "%7")
        send = self.runner.actions("send-keys")[0][0]
        self.assertEqual(send[-2:], ["%7", "Enter"])

    def test_active_turn_is_not_blocked(self) -> None:
        self.runner.screen = "Working (4s • esc to interrupt)\n› follow up"
        self.tmux.forward_text("steer now")
        self.assertEqual(len(self.runner.actions("paste-buffer")), 1)

    def test_tool_execution_is_not_blocked(self) -> None:
        self.runner.screen = "Running command\nWorking (12s • esc to interrupt)"
        self.tmux.forward_text("change the tool plan")
        self.assertEqual(len(self.runner.actions("paste-buffer")), 1)

    def test_capture_targets_the_resolved_pane(self) -> None:
        self.tmux.capture(42)
        capture = self.runner.actions("capture-pane")[0][0]
        self.assertIn("-42", capture)
        self.assertEqual(capture[-1], "%7")

    def test_approval_modal_blocks_prompt_without_pressing_enter(self) -> None:
        self.runner.screen = (
            "$ dangerous-command\n"
            "› 1. Yes, proceed\n"
            "  2. No, and tell Codex what to do differently\n"
        )
        with self.assertRaises(ApprovalModalOpen):
            self.tmux.forward_text("this must not approve")
        self.assertFalse(self.runner.actions("load-buffer"))
        self.assertFalse(self.runner.actions("send-keys"))

    def test_interrupt_targets_only_resolved_pane(self) -> None:
        self.runner.screen = "Working (4s • esc to interrupt)"
        self.tmux.interrupt()
        send = self.runner.actions("send-keys")[0][0]
        self.assertEqual(send[-2:], ["%7", "C-c"])

    def test_interrupt_does_not_send_ctrl_c_when_idle(self) -> None:
        with self.assertRaises(NotInterruptible):
            self.tmux.interrupt()
        self.assertFalse(self.runner.actions("send-keys"))

    def test_missing_session(self) -> None:
        self.runner.missing = True
        with self.assertRaises(SessionUnavailable):
            self.tmux.capture(20)
