import tempfile
import unittest

from agent_runtime import session_index
from agent_runtime.session_index import SessionIndex, pin_process_session


class SessionPinningTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(pin_process_session, None)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.index = SessionIndex(temporary.name)
        self.mine = self.index.create(project_name="mine")["session_id"]
        self.theirs = self.index.create(project_name="theirs")["session_id"]

    def test_without_a_pin_the_shared_index_decides(self):
        self.assertEqual(self.index.active()["session_id"], self.theirs)

    def test_a_pinned_process_ignores_other_processes_switching_sessions(self):
        pin_process_session(self.mine)
        self.assertEqual(self.index.active()["session_id"], self.mine)
        # What another agent process would do: write a different active session to the file.
        data = self.index.load()
        data["active_session_id"] = self.theirs
        self.index.save(data)
        self.assertEqual(self.index.active()["session_id"], self.mine)
        self.assertEqual(self.index.snapshot()["active_session_id"], self.mine)
        # A second index object in the same process shares the pin.
        self.assertEqual(SessionIndex(self.index.workspace_root).active()["session_id"], self.mine)

    def test_the_pin_follows_this_process_own_switches(self):
        pin_process_session(self.mine)
        self.index.set_active(self.theirs)
        self.assertEqual(self.index.active()["session_id"], self.theirs)
        created = self.index.create(project_name="third")["session_id"]
        self.assertEqual(self.index.active()["session_id"], created)
        self.assertEqual(session_index._pinned_session_id, created)


if __name__ == "__main__":
    unittest.main()
