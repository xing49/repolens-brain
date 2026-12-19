"""Check sampling and history isolation on a synthetic merge."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from git import Actor, Repo

from replay_commits import replay, sample


class ReplayTests(unittest.TestCase):
    @patch("replay_commits.PER_PROJECT", 2)
    def test_previews_use_only_the_first_parent_history(self):
        actor = Actor("Fixture", "test@example.invalid")
        with tempfile.TemporaryDirectory() as tmp, Repo.init(tmp) as repo:
            root = Path(tmp)
            folder = root / "src/demo"
            folder.mkdir(parents=True)

            def commit(title, value, parents=None):
                for name in ["z.py", "a.py"]:
                    (folder / name).write_text(f"def f():\n    return {value}\n", encoding="utf-8")
                repo.index.add(["src/demo/z.py", "src/demo/a.py"])
                return repo.index.commit(title, author=actor, committer=actor, parent_commits=parents)

            initial = commit("initial", "None")
            fix = commit("fix: return a list", "[]")
            topic = commit("topic reverting the fix", "None")
            merge = commit("merge topic", "None", [fix, topic])
            other = root / "notes.txt"
            other.write_text("unrelated", encoding="utf-8")
            repo.index.add(["notes.txt"])
            head = repo.index.commit("notes", author=actor, committer=actor)

            rows = sample(root, head.hexsha, "src/demo/")
            self.assertEqual([r["commit"] for r in rows], [merge.hexsha, fix.hexsha])
            self.assertEqual([r["parent"] for r in rows], [fix.hexsha, initial.hexsha])
            self.assertEqual([r["merge"] for r in rows], [True, False])
            self.assertEqual([r["path"] for r in rows], ["src/demo/a.py"] * 2)
            replay(root, rows)
            self.assertEqual(rows[0]["alerts"][0]["commit_id"], fix.hexsha)
            self.assertEqual(rows[1]["alerts"], [])
            self.assertEqual(repo.head.commit, head)
            self.assertFalse(repo.is_dirty(untracked_files=True))


if __name__ == "__main__":
    unittest.main()
