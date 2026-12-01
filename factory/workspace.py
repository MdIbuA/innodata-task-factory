"""Git plumbing: upstream clone, a sanitized base-only repo, and per-agent worktrees.

Agents never see the upstream clone. They work in worktrees of a *sanitized* repo that
contains a single commit (the base commit) and no remotes, so nothing after the base
commit (which may contain a real implementation of the feature) is reachable.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from .profile import Profile
from .util import log, run


@dataclass
class Workspace:
    profile: Profile
    cache_dir: Path

    @property
    def upstream(self) -> Path:
        return self.cache_dir / f"{self.profile.name}-upstream"

    @property
    def sanitized(self) -> Path:
        return self.cache_dir / f"{self.profile.name}-base"

    # ------------------------------------------------------------------ setup
    def ensure_upstream(self) -> None:
        if not (self.upstream / ".git").exists():
            log.info("cloning %s", self.profile.repo_url)
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            run(["git", "clone", "-q", self.profile.repo_url, str(self.upstream)])
        else:
            run(["git", "fetch", "-q", "--tags", "origin"], cwd=self.upstream, check=False)

    def resolve_base(self, ref: str | None = None) -> str:
        ref = ref or self.profile.base_ref
        sha = run(["git", "rev-parse", f"{ref}^{{commit}}"], cwd=self.upstream).stdout.strip()
        assert len(sha) == 40, sha
        return sha

    def ensure_sanitized(self, base_commit: str) -> None:
        marker = self.sanitized / ".tf-base"
        if marker.exists() and marker.read_text().strip() == base_commit:
            return
        shutil.rmtree(self.sanitized, ignore_errors=True)
        self.sanitized.mkdir(parents=True)
        run(["git", "init", "-q", "."], cwd=self.sanitized)
        run(["git", "fetch", "-q", "--depth", "1", str(self.upstream), base_commit], cwd=self.sanitized)
        run(["git", "checkout", "-q", "-b", "base", "FETCH_HEAD"], cwd=self.sanitized)
        run(["git", "config", "user.email", "factory@local"], cwd=self.sanitized)
        run(["git", "config", "user.name", "task-factory"], cwd=self.sanitized)
        marker.write_text(base_commit)
        # keep the marker out of `git status`
        (self.sanitized / ".git" / "info" / "exclude").write_text(".tf-base\n")

    # -------------------------------------------------------------- worktrees
    def worktree(self, dest: Path, base_commit: str) -> Path:
        """Fresh detached worktree at the base commit (replaces an existing one)."""
        self.drop_worktree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        run(["git", "worktree", "add", "-q", "--detach", str(dest), base_commit], cwd=self.sanitized)
        return dest

    def drop_worktree(self, dest: Path) -> None:
        if dest.exists():
            run(["git", "worktree", "remove", "--force", str(dest)], cwd=self.sanitized, check=False)
            shutil.rmtree(dest, ignore_errors=True)
        run(["git", "worktree", "prune"], cwd=self.sanitized, check=False)

    # ------------------------------------------------------------ upstream info
    def upstream_symbol_exists(self, symbol: str, base_commit: str) -> bool:
        """True if `symbol` appears in upstream source after the base commit but not at it."""
        ref = self.profile.upstream_ref
        paths = self.profile.source_dirs
        in_up = run(["git", "grep", "-q", "-w", "-F", symbol, ref, "--", *paths],
                    cwd=self.upstream, check=False).returncode == 0
        if not in_up:
            return False
        in_base = run(["git", "grep", "-q", "-w", "-F", symbol, base_commit, "--", *paths],
                      cwd=self.upstream, check=False).returncode == 0
        return not in_base

    def upstream_changelog_delta(self, base_commit: str) -> str:
        """Changelog lines added upstream after the base commit (features to avoid)."""
        diff = run(["git", "diff", base_commit, self.profile.upstream_ref, "--", self.profile.changelog],
                   cwd=self.upstream, check=False).stdout
        added = [l[1:] for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")]
        return "\n".join(added).strip()

    def upstream_commit_subjects(self, base_commit: str, limit: int = 200) -> list[str]:
        out = run(["git", "log", "--format=%s", f"{base_commit}..{self.profile.upstream_ref}", f"-{limit}"],
                  cwd=self.upstream, check=False).stdout
        return [l for l in out.splitlines() if l.strip()]


def diff_paths(repo: Path, base_commit: str, paths: list[str], include_untracked: bool = True) -> str:
    """Unified diff (base -> working tree) restricted to `paths`, including new files."""
    if include_untracked:
        run(["git", "add", "-N", "--", *paths], cwd=repo, check=False)
    out = run(["git", "diff", "--binary", base_commit, "--", *paths], cwd=repo).stdout
    return out


def changed_files(repo: Path, base_commit: str) -> list[str]:
    run(["git", "add", "-N", "."], cwd=repo, check=False)
    out = run(["git", "diff", "--name-only", base_commit], cwd=repo).stdout
    return [l for l in out.splitlines() if l]
