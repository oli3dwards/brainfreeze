from brainfreeze.project import git_info, lane, project_key, safe_name
from tests.helpers import TempDirCase, git, make_repo


class ProjectKeyTests(TempDirCase):
    def test_subdir_and_worktree_share_key(self):
        repo = make_repo(self.tmp / "shop-app")
        (repo / "src" / "deep").mkdir(parents=True)
        wt = self.tmp / "shop-app-feature"
        git(repo, "worktree", "add", "-q", "-b", "feature", str(wt))
        self.assertEqual(project_key(repo), "shop-app")
        self.assertEqual(project_key(repo / "src" / "deep"), "shop-app")
        self.assertEqual(project_key(wt), "shop-app")

    def test_non_git_is_general(self):
        d = self.tmp / "Downloads"
        d.mkdir()
        self.assertEqual(project_key(d), "_general")
        self.assertEqual(lane(d), "main")

    def test_override_file(self):
        repo = make_repo(self.tmp / "client-x-portal")
        (repo / ".brainfreeze").write_text("portal\n")
        (repo / "sub").mkdir()
        self.assertEqual(project_key(repo / "sub"), "portal")

    def test_override_file_is_made_safe(self):
        repo = make_repo(self.tmp / "r")
        (repo / ".brainfreeze").write_text("../../evil\n")
        key = project_key(repo)
        self.assertNotIn("/", key)
        self.assertFalse(key.startswith("."))


class LaneTests(TempDirCase):
    def test_slash_branch_lane(self):
        repo = make_repo(self.tmp / "r")
        git(repo, "checkout", "-q", "-b", "feat/login")
        self.assertEqual(lane(repo), "feat__login")

    def test_detached_head_lane_is_worktree_name(self):
        repo = make_repo(self.tmp / "r")
        wt = self.tmp / "r-hotfix"
        git(repo, "worktree", "add", "-q", "--detach", str(wt))
        self.assertEqual(lane(wt), "r-hotfix")

    def test_two_branches_two_lanes(self):
        repo = make_repo(self.tmp / "r", branch="main")
        wt = self.tmp / "r2"
        git(repo, "worktree", "add", "-q", "-b", "other", str(wt))
        self.assertEqual(lane(repo), "main")
        self.assertEqual(lane(wt), "other")

    def test_safe_name(self):
        self.assertEqual(safe_name("feat/a b:c"), "feat__a-b-c")
        self.assertEqual(len(safe_name("x" * 200)), 80)
        self.assertEqual(safe_name(".."), "_")
        self.assertEqual(safe_name(""), "_")


class GitInfoTests(TempDirCase):
    def test_git_info(self):
        repo = make_repo(self.tmp / "r")
        (repo / "new.txt").write_text("x")
        info = git_info(repo)
        self.assertEqual(info["branch"], "main")
        self.assertEqual(len(info["commit"]) >= 7, True)
        self.assertEqual(info["changed_files"], 1)
        self.assertEqual(info["remote"], "")

    def test_git_info_non_git(self):
        d = self.tmp / "plain"
        d.mkdir()
        self.assertEqual(git_info(d), {"branch": "", "commit": "", "remote": "", "changed_files": 0})
