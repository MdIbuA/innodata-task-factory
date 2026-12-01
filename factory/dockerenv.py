"""Docker environment: render the task Dockerfile, build the image once per base commit,
and run graded test probes inside it exactly the way the Harbor verifier does."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from .profile import Profile
from .util import ASSETS, log, run

EXTRA_CERTS_README = (
    "Optional extra CA certificates (*.crt) installed into the image at build time.\n"
    "Leave this directory without .crt files for a normal build. It exists only so the\n"
    "environment can be built behind a TLS-intercepting corporate proxy.\n"
)


def render_dockerfile(profile: Profile, base_commit: str) -> str:
    text = (ASSETS / "Dockerfile").read_text()
    return (
        text.replace("__BASE_IMAGE__", profile.base_image)
        .replace("__WORKDIR__", profile.workdir)
        .replace("__REPO_URL__", profile.repo_url)
        .replace("__BASE_COMMIT__", base_commit)
        .replace("__INSTALL_CMD__", profile.install_cmd)
    )


def write_environment_dir(dest: Path, profile: Profile, base_commit: str, extra_ca: Path | None = None) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "Dockerfile").write_text(render_dockerfile(profile, base_commit))
    certs = dest / "extra-certs"
    certs.mkdir(exist_ok=True)
    (certs / "README.md").write_text(EXTRA_CERTS_README)
    for old in certs.glob("*.crt"):
        old.unlink()
    if extra_ca:
        shutil.copy(extra_ca, certs / "extra-ca.crt")


class DockerEnv:
    """One built image per (profile, base commit); probes run with networking disabled."""

    def __init__(self, profile: Profile, base_commit: str, cache_dir: Path, extra_ca: Path | None = None):
        self.profile = profile
        self.base_commit = base_commit
        self.extra_ca = extra_ca
        self.env_dir = cache_dir / f"env-{profile.name}-{base_commit[:12]}"
        digest = hashlib.sha256(render_dockerfile(profile, base_commit).encode()).hexdigest()[:10]
        self.image = f"taskfactory/{profile.name}:{base_commit[:12]}-{digest}"

    def build(self) -> str:
        write_environment_dir(self.env_dir, self.profile, self.base_commit, self.extra_ca)
        if run(["docker", "image", "inspect", self.image], check=False).returncode == 0:
            return self.image
        log.info("building image %s (first build takes a few minutes)", self.image)
        run(["docker", "build", "-q", "-t", self.image, str(self.env_dir)], timeout=1800)
        return self.image

    def probe(self, bundle: Path, patches: list[str] | None = None, targets: list[str] | None = None,
              timeout: int = 900) -> dict:
        """Apply `patches` (unified diffs) on top of the base commit, run the graded suite
        from `bundle`, and return {"tests": {nodeid: outcome}, "collect_errors": [...], "log": str}."""
        with tempfile.TemporaryDirectory(prefix="tf-probe-") as tmp:
            tmp = Path(tmp)
            (tmp / "patches").mkdir()
            apply_cmds = []
            for i, patch in enumerate(patches or []):
                if not patch.strip():
                    continue
                (tmp / "patches" / f"{i:02d}.patch").write_text(patch)
                apply_cmds.append(f"git apply --whitespace=nowarn /patches/{i:02d}.patch")
            (tmp / "out").mkdir()
            script = " && ".join(["cd " + self.profile.workdir, *apply_cmds]) or "true"
            target_args = " ".join(f"'{t}'" for t in (targets or []))
            cmd = (
                f"{script} || {{ echo PATCH_APPLY_FAILED; exit 3; }}; "
                f"bash /tests/run_suite.sh {self.profile.workdir} /tests /out/results.json {target_args}"
            )
            name = f"tf-probe-{uuid.uuid4().hex[:12]}"
            try:
                proc = run(
                ["docker", "run", "--rm", "--name", name, "--network", "none",
                 "-v", f"{bundle.resolve()}:/tests:ro",
                 "-v", f"{tmp / 'patches'}:/patches:ro",
                 "-v", f"{tmp / 'out'}:/out",
                 self.image, "bash", "-c", cmd],
                check=False, timeout=timeout,
                )
            except subprocess.TimeoutExpired:
                # e.g. a mutant that turns a loop infinite: report it, never crash the pipeline
                run(["docker", "kill", name], check=False)
                return {"tests": {}, "collect_errors": ["<timeout>"], "log": "TIMEOUT", "timeout": True}
            output = (proc.stdout or "") + (proc.stderr or "")
            if "PATCH_APPLY_FAILED" in output:
                return {"tests": {}, "collect_errors": ["<patch failed to apply>"], "log": output,
                        "patch_failed": True}
            results_file = tmp / "out" / "results.json"
            if not results_file.exists():
                return {"tests": {}, "collect_errors": ["<no report>"], "log": output}
            data = json.loads(results_file.read_text())
            data["log"] = output
            return data
