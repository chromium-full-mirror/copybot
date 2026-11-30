# Copyright 2024 The ChromiumOS Authors
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.

"""Gerrit python library.

This library contains all of the functionality for gerrit used by copybot.
"""

from __future__ import annotations

import contextlib
import dataclasses
import enum
import json
import logging
import os
import pathlib
import re
import shlex
import subprocess
import tempfile
import time
from typing import (
    Any,
    Dict,
    Iterable,
    List,
    Optional,
    Pattern,
    Protocol,
    Sequence,
    Tuple,
    Union,
)

import requests  # pylint: disable=import-error


logger = logging.getLogger(__name__)

# Matches a full 40-character commit hash.
_COMMIT_HASH_PATTERN = re.compile(r"\b[0-9a-f]{40}\b")

# Matches a full 40-character parent commit hash.
_PARENT_COMMIT_HASH_PATTERN = re.compile(r"(?<=parent )\b[0-9a-f]{40}\b")

# Matches Gerrit / git cherry-pick -x source commit footer.
_CHERRY_PICKED_FROM_PATTERN = re.compile(
    r"\(cherry picked from commit ([0-9a-f]{40})\)"
)


def backoff(delay=2, retries=3):
    def decorator(func):
        def wrapper(*args, **kwargs):
            current_retry = 0
            current_delay = delay
            while current_retry < retries:
                try:
                    return func(*args, **kwargs)
                except requests.exceptions.HTTPError as e:
                    current_retry += 1
                    if current_retry >= retries:
                        logger.error("Failure after %d retries: %s", retries, e)
                        raise e

                    time.sleep(current_delay)
                    current_delay *= 2

        return wrapper

    return decorator


class MergeConflictBehavior(enum.Enum):
    """How to behave on merge conflicts.

    FAIL: Stop immediately. Don't upload anything.
    SKIP: Skip the commit that failed to merge. Summarize the failed
        commits at the end of the execution, and exit failure status.
    STOP: Stop immediately. Upload staged changes prior to conflict.
    ALLOW_CONFLICT: Commit the conflicted CL with conflicts.  Summarize
        the conflicted CLs at the end of execution, and exit failure
        status.  Conflicted CLs WILL be uploaded to the downstream.
        "Commit: false" will be added to the commit message to prevent
        GoB from committing conflicted changes before they are edited.
    """

    FAIL = enum.auto()
    SKIP = enum.auto()
    STOP = enum.auto()
    ALLOW_CONFLICT = enum.auto()


class ExclusionBehavior(enum.Enum):
    """How to behave on exclusions.

    DROP: Drop any CL containing content in the excluded directories.
        This method uses git path exclusions and generally runs faster.
    FILTER: Filter out files/folders matching the exclusion rules from
        the target CLs.
    """

    DROP = enum.auto()
    FILTER = enum.auto()


class MergeConflictError(Exception):
    """A commit cannot be cherry-picked due to a conflict."""


class EmptyCommitError(Exception):
    """A commit cannot be cherry-picked as it results in an empty commit."""


class CommitDoesNotApplyError(Exception):
    """A commit cannot be cherry-picked as it does not apply."""


class CopybotFatalError(Exception):
    """Copybot fatal error."""

    enum_name = "FAILURE_UNKNOWN"

    def __init__(
        self,
        *args: str,
        commits: Optional[Sequence[str]] = None,
        **kwargs: str,
    ):
        self.commits = commits
        super().__init__(*args, **kwargs)


class FetchError(CopybotFatalError):
    """Copybot died as it has failed to fetch."""

    enum_name = "FAILURE_UPSTREAM_FETCH_ERROR"


class UpstreamFetchError(FetchError):
    """Copybot died as the upstream failed to fetch."""

    enum_name = "FAILURE_UPSTREAM_FETCH_ERROR"


class DownstreamFetchError(FetchError):
    """Copybot died as the downstream failed to fetch."""

    enum_name = "FAILURE_DOWNSTREAM_FETCH_ERROR"


class PushError(CopybotFatalError):
    """Copybot died as it failed to push to the downstream GoB host."""

    enum_name = "FAILURE_DOWNSTREAM_PUSH_ERROR"


class MergeConflictsError(CopybotFatalError):
    """Copybot ran, but encountered merge conflicts."""

    enum_name = "FAILURE_MERGE_CONFLICTS"


@dataclasses.dataclass
class GerritClInfo:
    """Stores information for a Gerrit CL."""

    def __init__(self, change_id: str, hashtags: str, ref: str) -> None:
        """Initialize the Gerrit CL Info.

        Args:
            change_id: Change ID on Gerrit for this change.
            hashtags: Hashtags associated with this change
            ref: Current ref for this changes to be able to form a refspec
        """
        self.change_id = change_id
        self.hashtags = hashtags
        self.current_ref = ref


class GitRepoInterface(Protocol):
    """Interface for common Git repository actions."""

    git_dir: pathlib.Path
    first_parent: bool

    def __init__(
        self,
        git_dir: Union[str, "os.PathLike[str]"],
        first_parent: bool = True,
    ) -> None: ...

    def rev_parse(self, rev: str = "HEAD") -> str: ...

    def fetch(self, remote: str, ref: str = "", subtree: str = "") -> str: ...

    def checkout(self, ref: str, *args: str) -> None: ...

    def log(
        self,
        revision_range: str = "HEAD",
        fmt: str = "",
        num: int = 0,
        subtree: Union[str, "os.PathLike[str]"] = "",
        exclude_file_patterns: Iterable[str | "os.PathLike[str]"] = (),
    ) -> str: ...

    def log_raw(self, *args) -> str: ...

    def log_hashes(
        self,
        revision_range: str | None = "HEAD",
        num: int = 0,
        subtree: Union[str, "os.PathLike[str]"] = "",
        exclude_file_patterns: Iterable[str | "os.PathLike[str]"] = (),
    ) -> List[str]: ...

    def get_commit_message(self, rev: str = "HEAD") -> str: ...

    def get_author_email(self, rev: str = "HEAD") -> str: ...

    def get_author_name(self, rev: str = "HEAD") -> str: ...

    def get_subject(self, rev: str = "HEAD") -> str: ...

    def commit_file_list(self, rev: str = "HEAD") -> List[str]: ...

    def reword(
        self, new_message: str, sign_off: bool = False, update_author: str = ""
    ) -> str: ...

    def filter_commit(
        self,
        rev: str = "HEAD",
        patch_dir: Union[str, "os.PathLike[str]"] = "",
        files: Iterable[str] = (),
    ): ...

    def cherry_pick(
        self,
        rev: str,
        patch_dir: Union[str, "os.PathLike[str]"] = "",
        upstream_subtree: Union[str, "os.PathLike[str]"] = "",
        downstream_subtree: Union[str, "os.PathLike[str]"] = "",
        include_paths: Optional[List[Union[str, "Pattern[str]"]]] = None,
        exclude_paths: Optional[List[Union[str, "os.PathLike[str]"]]] = None,
        allow_conflict: bool = False,
    ) -> None: ...

    def push(
        self, url: str, refspec: str, options: Iterable[str] = ()
    ) -> None: ...

    def get_cl_count(
        self,
        original_rev: str,
        current_rev: str | None,
        subtree: Union[str, "os.PathLike[str]"] = "",
    ) -> int: ...

    def add_remote(
        self,
        url: str,
        name: str,
    ) -> None: ...

    def ls_remote_branches(
        self,
        remote: str,
        pattern: str = "refs/heads/*",
    ) -> Dict[str, str]: ...

    def merge_base(
        self,
        rev1: str,
        rev2: str,
    ) -> str: ...

    def is_merge_commit(
        self,
        rev: str,
    ) -> bool: ...

    def reset_hard(self) -> None: ...

    def cherry_pick_abort(self) -> None: ...


class GitRepo:
    """Class wrapping common Git repository actions."""

    def __init__(
        self,
        git_dir: Union[str, "os.PathLike[str]"],
        first_parent: bool = True,
    ) -> None:
        """Do a `git init` to create a new repository."""
        self.git_dir = pathlib.Path(git_dir)
        self.first_parent = first_parent
        if not (self.git_dir / ".git").exists():
            self._run_git("init", "-b", "main")

    def _run_git(
        self, *args: Any, **kwargs: Any
    ) -> "subprocess.CompletedProcess[str]":
        """Wrapper to run git with the provided arguments."""
        argv = ["git", "-C", self.git_dir, "--no-pager", *args]
        logger.info("Run `%s`", " ".join(shlex.quote(str(arg)) for arg in argv))
        kwargs.setdefault("encoding", "utf-8")
        kwargs.setdefault("errors", "replace")
        log_errors = kwargs.pop("log_errors", True)
        try:
            return subprocess.run(
                argv,
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                **kwargs,
            )
        except subprocess.CalledProcessError as e:
            if log_errors:
                logger.error(
                    "Git command failed: %s",
                    " ".join(shlex.quote(str(arg)) for arg in argv),
                )
                if e.stdout:
                    logger.error("  STDOUT:")
                    for line in e.stdout.splitlines():
                        logger.error("    %s", line)
                if e.stderr:
                    logger.error("  STDERR:")
                    for line in e.stderr.splitlines():
                        if (
                            line.strip().startswith(
                                "remote: Processing changes"
                            )
                            or "Transient error string identified in STDERR:"
                            in line
                        ):
                            continue
                        logger.error("    %s", line)
            raise

    def rev_parse(self, rev: str = "HEAD") -> str:
        """Do a `git rev-parse`."""
        result = self._run_git("rev-parse", rev)
        return result.stdout.rstrip()

    def cat_file(
        self,
        rev: str = "HEAD",
        path: Union[str, "os.PathLike[str]"] = "",
        get_type=False,
        get_parents=False,
    ) -> str:
        """Do a `git rev-parse`."""
        extra_args = []
        rev_string = rev
        if get_type:
            extra_args.append("-t")
        if get_parents:
            extra_args.append("-p")
        if path:
            rev_string += ":" + str(path)
        extra_args.append(rev_string)
        result = self._run_git("cat-file", *extra_args)
        return str(result.stdout.rstrip())

    def fetch(self, remote: str, ref: str = "", subtree: str = "") -> str:
        """Do a `git fetch`.

        Returns:
            The full commit hash corresponding to FETCH_HEAD.
        """
        extra_args = []
        if ref:
            extra_args.append(ref)
        self._run_git("fetch", remote, *extra_args)
        return self.log(
            revision_range="FETCH_HEAD", num=1, fmt="%H", subtree=subtree
        )

    def checkout(self, ref: str, *args: str) -> None:
        """Do a `git checkout`."""
        self._run_git("checkout", *args, ref)

    def log(
        self,
        revision_range: str = "HEAD",
        fmt: str = "",
        num: int = 0,
        subtree: Union[str, "os.PathLike[str]"] = "",
        exclude_file_patterns: Iterable[str | "os.PathLike[str]"] = (),
    ) -> str:
        """Do a `git log`."""
        extra_args = (
            ["--first-parent"] if self.first_parent else ["--topo-order"]
        )
        if fmt:
            extra_args.append(f"--format={fmt}")
        if num:
            extra_args.append(f"-n{num}")
        extra_args.append("--")
        extra_args.extend(
            [f":!{path}" for path in (exclude_file_patterns or [])]
        )
        if subtree:
            extra_args.append(str(subtree))
        result = self._run_git("log", revision_range, *extra_args)
        return result.stdout.strip()

    def log_raw(self, *args) -> str:
        """Raw version of git log simply passing all provided args."""
        result = self._run_git("log", *args)
        return result.stdout.strip()

    def log_hashes(
        self,
        revision_range: str | None = "HEAD",
        num: int = 0,
        subtree: Union[str, "os.PathLike[str]"] = "",
        exclude_file_patterns: Iterable[str | "os.PathLike[str]"] = (),
    ) -> List[str]:
        """Get the commit log as a list of commit hashes."""
        assert revision_range is not None
        result = self.log(
            revision_range=revision_range,
            fmt="%H",
            num=num,
            subtree=subtree,
            exclude_file_patterns=exclude_file_patterns,
        )
        return result.splitlines()

    def get_commit_message(self, rev: str = "HEAD") -> str:
        """Get a commit message of a commit."""
        return self.log(revision_range=rev, num=1, fmt="%B")

    def get_author_email(self, rev: str = "HEAD") -> str:
        """Get the authors email of a commit."""
        return self.log(revision_range=rev, num=1, fmt="%aE")

    def get_author_name(self, rev: str = "HEAD") -> str:
        """Get the authors name of a commit."""
        return self.log(revision_range=rev, num=1, fmt="%aN")

    def get_subject(self, rev: str = "HEAD") -> str:
        """Get the subject of a commit."""
        return self.log(revision_range=rev, num=1, fmt="%s")

    def commit_file_list(self, rev: str = "HEAD") -> List[str]:
        """Get the files modified by a commit."""
        result = self._run_git(
            "show",
            "-m",
            "--first-parent",
            "--pretty=",
            "--name-only",
            rev,
        )
        return result.stdout.splitlines()

    def show(
        self, rev: str = "HEAD", files: Iterable[str] = (), patch_dir=""
    ) -> str:
        """Do a `git show`."""
        extra_args = ["--binary", "--output", f"{patch_dir}/filtered.patch"]
        if files:
            extra_args.append("--")
            extra_args.extend(files)

        self._run_git("show", rev, *extra_args)
        return f"{patch_dir}/filtered.patch"

    def apply(
        self,
        patch: Union[str, "os.PathLike[str]"],
        path: Union[str, "os.PathLike[str]"] = "",
        include_paths: Optional[List[Union[str, "Pattern[str]"]]] = None,
        exclude_paths: Optional[List[Union[str, "os.PathLike[str]"]]] = None,
        extra_args=None,
        log_errors: bool = True,
    ) -> "subprocess.CompletedProcess[str]":
        """Apply a patch to the staging area."""
        if extra_args is None:
            extra_args = []
        if path and str(path) != ".":
            extra_args.append(f"--directory={path}")
        if include_paths:
            extra_args.extend(f"--include={path}" for path in include_paths)
        if exclude_paths:
            extra_args.extend(f"--exclude={path}" for path in exclude_paths)

        extra_args.append(str(patch))
        return self._run_git("apply", *extra_args, log_errors=log_errors)

    def commit(
        self,
        message: str,
        amend: bool = False,
        sign_off: bool = False,
        stage: bool = False,
        update_author: str = "",
        allow_empty: bool = False,
        log_errors: bool = True,
    ) -> str:
        """Create a commit.

        Returns:
            The commit hash.
        """
        extra_args = []
        if update_author:
            extra_args.extend(["--author", update_author])
        if stage:
            extra_args.append("--all")
        if amend:
            extra_args.append("--amend")
        if sign_off:
            extra_args.append("--signoff")
        if allow_empty:
            extra_args.append("--allow-empty")
        self._run_git(
            "commit", *extra_args, "-m", message, log_errors=log_errors
        )
        return self.rev_parse()

    def reword(
        self, new_message: str, sign_off: bool = False, update_author: str = ""
    ) -> str:
        """Reword the commit at HEAD.

        Returns:
            The new commit hash.
        """
        return self.commit(
            new_message,
            amend=True,
            sign_off=sign_off,
            update_author=update_author,
        )

    def format_patch(
        self,
        rev: str,
        output_path: Union[str, "os.PathLike[str]"],
        num: int = 1,
        relative_path: Union[str, "os.PathLike[str]"] = "",
    ) -> pathlib.Path:
        """Generate patch from revision with an optional relative path.

        Returns:
            Path of the output patch.
        """
        extra_args = ["--binary"]
        if relative_path and str(relative_path) != ".":
            extra_args.append(f"--relative={relative_path}")
        extra_args.extend(
            [
                f"-{num}",
                "--full-index",
                rev,
                f"--output-directory={output_path}",
            ]
        )

        result = self._run_git("format-patch", *extra_args)
        return pathlib.Path(result.stdout.rstrip())

    def add(
        self,
        paths: list[Union[str, "os.PathLike[str]"]],
        stage: bool = False,
        force: bool = False,
    ) -> "subprocess.CompletedProcess[str]":
        """Add unstaged files."""
        extra_args = []
        if stage:
            extra_args.append("--all")
        if force:
            extra_args.append("--force")
        if paths and not all(not item for item in paths):
            extra_args.extend([str(path) for path in paths])
        return self._run_git("add", *extra_args)

    def get_subtree_lowest_working_dir(
        self, path: Union[str, "os.PathLike[str]"], rev: str = ""
    ) -> Union[str, "os.PathLike[str]"]:
        """Get the lowest working directory path for subtree."""
        patch_dir = pathlib.Path(self.git_dir)
        if path:
            patch_dir = patch_dir / path
        subtree = path
        if rev:
            if self.cat_file(rev=rev, path=path, get_type=True) == "blob":
                subtree = pathlib.Path(path).parents[0]
        else:
            if not patch_dir.is_dir():
                subtree = pathlib.Path(path).parents[0]
        return subtree

    @contextlib.contextmanager
    def temp_worktree(self, rev="HEAD"):
        """Context manager to create and destroy a temporary worktree."""
        # pylint: disable=consider-using-with
        tmpdir = tempfile.TemporaryDirectory()
        try:
            worktree_dir = pathlib.Path(tmpdir.name)
            self._run_git("worktree", "add", "-d", worktree_dir, rev)
            try:
                yield self.__class__(worktree_dir)
            finally:
                self._run_git("worktree", "remove", "--force", worktree_dir)
        finally:
            # We use a try/finally to cleanup the temporary directory
            # instead of a context manager as, in the successful
            # condition, the worktree directory will no longer exist
            # (git will have removed it).  In Python 3.10+, one can
            # use ignore_cleanup_errors=True, but the chroot is on
            # Python 3.6 right now.
            try:
                tmpdir.cleanup()
            except FileNotFoundError:
                pass

    def filter_commit(
        self,
        rev: str = "HEAD",
        patch_dir: Union[str, "os.PathLike[str]"] = "",
        files: Iterable[str] = (),
    ):
        """Filter a commit to just certain files.

        Returns:
            The new commit hash.
        """
        old_message = self.get_commit_message(rev)
        patch = self.show(rev, files, patch_dir)

        with self.temp_worktree(f"{rev}~1") as worktree:
            worktree.apply(patch)
            worktree.add([], stage=True, force=True)
            return worktree.commit(old_message)

    def get_parents(
        self,
        rev: str = "HEAD",
    ) -> list[str]:
        result = self.cat_file(rev=rev, get_parents=True)
        return re.findall(_PARENT_COMMIT_HASH_PATTERN, result)

    def is_merge_commit(
        self,
        rev: str = "HEAD",
    ) -> bool:
        return len(self.get_parents(rev)) > 1

    def reset_hard(self) -> None:
        """Do a `git reset --hard`."""
        self._run_git("reset", "--hard")

    def cherry_pick_abort(self) -> None:
        """Do a `git cherry-pick --abort`."""
        try:
            self._run_git("cherry-pick", "--abort", log_errors=False)
        except subprocess.CalledProcessError as e:
            # Ignore if we are not in a cherry-pick state
            if (
                "no cherry-pick in progress" not in e.stderr
                and "no cherry-pick or revert in progress" not in e.stderr
            ):
                logger.error(
                    "Git command failed: %s\nSTDERR: %s",
                    " ".join(shlex.quote(str(arg)) for arg in e.cmd),
                    e.stderr,
                )
                raise

    def cherry_pick(
        self,
        rev: str,
        patch_dir: Union[str, "os.PathLike[str]"] = "",
        upstream_subtree: Union[str, "os.PathLike[str]"] = "",
        downstream_subtree: Union[str, "os.PathLike[str]"] = "",
        include_paths: Optional[List[Union[str, "Pattern[str]"]]] = None,
        exclude_paths: Optional[List[Union[str, "os.PathLike[str]"]]] = None,
        allow_conflict: bool = False,
    ) -> None:
        """Do a `git cherry-pick`.

        This will first try without any merge options, and if that fails,
        try again with -Xpatience, which is slower, but may be more likely
        to resolve a merge conflict.

        Raises:
            EmptyCommitError: The resultant commit was empty and should be
                skipped.
            CommitDoesNotApplyError: The desired upstream CL does not apply
                to the downstream repo.
            MergeConflictError: There was a merge conflict that could not
                be resolved automatically with -Xpatience.
        """

        def _try_cherry_pick(extra_flags: List[str]) -> None:
            try:
                self._run_git(
                    "cherry-pick", "-x", rev, *extra_flags, log_errors=False
                )
            except subprocess.CalledProcessError as e:
                is_empty = (
                    "The previous cherry-pick is now empty" in e.stderr
                    or "The previous cherry-pick is now empty" in e.stdout
                )
                try:
                    self._run_git("rev-parse", "--verify", "CHERRY_PICK_HEAD")
                    if not is_empty:
                        logger.warning("Could not cherry-pick")
                except subprocess.CalledProcessError as err:
                    if "is a merge but no -m option was given" in e.stderr:
                        logger.warning("Merge commit detected")
                    raise MergeConflictError() from err
                if allow_conflict:
                    if is_empty:
                        self.cherry_pick_abort()
                        raise EmptyCommitError() from e
                    if "patch does not apply" in e.stderr:
                        logger.warning("Patch does not apply to downstream")
                        raise CommitDoesNotApplyError() from e
                    self.add([downstream_subtree], stage=True, force=True)
                    try:
                        self.commit(
                            self.get_commit_message(rev),
                            amend=False,
                            sign_off=False,
                            stage=True,
                            log_errors=False,
                        )
                    except subprocess.CalledProcessError as commit_err:
                        if (
                            "nothing to commit" in commit_err.stdout
                            or "nothing to commit" in commit_err.stderr
                        ):
                            self.cherry_pick_abort()
                            raise EmptyCommitError() from commit_err
                        raise
                else:
                    self.cherry_pick_abort()
                    if is_empty:
                        raise EmptyCommitError() from e
                    raise MergeConflictError() from e

        cherry_pick_flag_list: List[List[str]] = []
        if self.is_merge_commit(rev):
            cherry_pick_flag_list += [
                ["-m", "1"],
                ["-m", "1", "-Xpatience"],
                ["-m", "2"],
                ["-m", "2", "-Xpatience"],
            ]
        else:
            cherry_pick_flag_list += [
                [],
                ["-Xpatience"],
            ]
        if downstream_subtree or upstream_subtree or include_paths:
            cherry_pick_flag_list = []
        for flags in cherry_pick_flag_list:
            try:
                _try_cherry_pick(flags)
            except MergeConflictError:
                continue
            else:
                return
        if cherry_pick_flag_list and not exclude_paths:
            raise MergeConflictError()
        if self.is_merge_commit(rev):
            applied_cl = False
            for parent in self.get_parents(rev):
                try:
                    patch = pathlib.Path(patch_dir) / f"{parent}_{rev}.patch"
                    self._run_git(
                        "diff",
                        "--full-index",
                        "--binary",
                        parent,
                        rev,
                        f"--output={patch}",
                    )
                    self.apply(
                        patch=patch,
                        path=self.get_subtree_lowest_working_dir(
                            path=downstream_subtree
                        ),
                        include_paths=include_paths,
                        exclude_paths=exclude_paths,
                        log_errors=False,
                    )
                except subprocess.CalledProcessError as e:
                    if (
                        'No valid patches in input (allow with "--allow-empty")'
                        in e.stderr
                    ):
                        raise EmptyCommitError() from e
                    continue
                else:
                    applied_cl = True
                    break
            if not applied_cl:
                raise MergeConflictError()
        else:
            patch = self.format_patch(
                rev,
                patch_dir,
                1,
                self.get_subtree_lowest_working_dir(
                    rev=rev,
                    path=upstream_subtree,
                ),
            )
            apply_flag_list: list[list[str]] = [
                # Attempt to apply the formatted patch
                # without any additional flags
                [],
                ["--3way"],
            ]
            stored_exception = None
            for args in apply_flag_list:
                try:
                    self.apply(
                        patch=patch,
                        path=self.get_subtree_lowest_working_dir(
                            path=downstream_subtree
                        ),
                        include_paths=include_paths,
                        exclude_paths=exclude_paths,
                        extra_args=args,
                        log_errors=False,
                    )
                    stored_exception = None
                    break
                except subprocess.CalledProcessError as e:
                    if (
                        'No valid patches in input (allow with "--allow-empty")'
                        in e.stderr
                    ):
                        raise EmptyCommitError() from e
                    stored_exception = e
            if stored_exception and not allow_conflict:
                self.reset_hard()
                raise MergeConflictError() from stored_exception
        self.add([downstream_subtree], stage=True, force=True)
        try:
            self.commit(
                self.get_commit_message(rev),
                amend=False,
                sign_off=False,
                stage=True,
                log_errors=False,
            )
        except subprocess.CalledProcessError as e:
            if "nothing to commit, working tree clean" in e.stdout:
                raise EmptyCommitError() from e
            raise
        return

    def push(self, url: str, refspec: str, options: Iterable[str] = ()) -> None:
        """Do a `git push`."""
        args = []

        if options:
            for option in options:
                args.extend(["-o", option])

        args.append(url)
        args.append(refspec)
        self._run_git("push", *args)

    def get_cl_count(
        self,
        original_rev: str,
        current_rev: str | None,
        subtree: Union[str, "os.PathLike[str]"] = "",
    ) -> int:
        """Get the number of CLs between the specified revisions."""
        if not original_rev or not current_rev:
            return 0
        args = ["--count"]
        if self.first_parent:
            args.insert(0, "--first-parent")
        args.append(f"{original_rev}..{current_rev}")
        if subtree:
            args.append("--")
            args.append(str(subtree))
        result = self._run_git("rev-list", *args)
        return int(result.stdout.rstrip())

    def add_remote(
        self,
        url: str,
        name: str,
    ) -> None:
        try:
            self._run_git("remote", "set-url", name, url, log_errors=False)
        except subprocess.CalledProcessError:
            self._run_git("remote", "add", name, url)

    def ls_remote_branches(
        self,
        remote: str,
        pattern: str = "refs/heads/*",
    ) -> Dict[str, str]:
        """List branches on a remote repository via `git ls-remote --heads`."""
        result = self._run_git("ls-remote", "--heads", remote, pattern)
        branches: Dict[str, str] = {}
        prefix = "refs/heads/"
        for line in result.stdout.splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2 and parts[1].startswith(prefix):
                branches[parts[1][len(prefix) :]] = parts[0]
        return branches

    def merge_base(
        self,
        rev1: str,
        rev2: str,
    ) -> str:
        """Find the best common ancestor between two commits."""
        result = self._run_git("merge-base", rev1, rev2)
        return result.stdout.strip()


def _pseudoheader_pattern(separator: str = ":="):
    # Matches lines that look like a "header" (the conventional footer
    # lines in a commit message).
    return re.compile(rf"^(?:[A-Za-z0-9]+-)*[A-Za-z0-9]+[{separator}]\s*")


class Pseudoheaders:
    """Dictionary-like object for the pseudoheaders from a commit message.

    The pseudoheaders are the header-like lines often found in the
    bottom of a commit message.  Header names are case-insensitive.

    Pseudoheaders are parsed the same way that the "git footers"
    command parses them.
    """

    def __init__(
        self,
        header_list: Iterable[
            Union[Tuple[str, str], Tuple[str, str, str]]
        ] = (),
    ) -> None:
        self._header_list: List[List[str]] = []
        if header_list:
            for item in header_list:
                if len(item) == 3:
                    self._header_list.append(list(item))
                elif len(item) == 2:
                    name, value = item
                    sep = "=" if name.upper() in ("BUG", "TEST") else ": "
                    self._header_list.append([name, value, sep])

    @classmethod
    def from_commit_message(
        cls, commit_message: str, offset: int = 1, separator: str = ":="
    ) -> Tuple["Pseudoheaders", str]:
        """Parse pseudoheaders from a commit message.

        Args:
            commit_message: commit message from git log.
            offset: which line to start processing the message from.
                Lines less than the offset will not be altered.
            separator: character used to separate tag from value

        Returns:
            Two values, a Pseudoheaders dictionary, and the commit
            message without any pseudoheaders.
        """
        message_lines = commit_message.splitlines()
        rewritten_message = []

        header_list = []
        for i, line in enumerate(message_lines):
            match = _pseudoheader_pattern(separator).match(line)
            if i < offset or not match:
                rewritten_message.append(line)
            else:
                match_str = match.group(0)
                sep_idx = -1
                for c_idx, c in enumerate(match_str):
                    if c in separator:
                        sep_idx = c_idx
                        break
                name = line[:sep_idx]
                sep_char = line[sep_idx : match.end()]
                value = line[match.end() :]
                header_list.append((name, value.strip(), sep_char))

        return cls(header_list), "".join(
            f"{line}\n" for line in rewritten_message
        )

    def prefix(
        self, prefix: str = "Original-", keep: Iterable[str] = ()
    ) -> "Pseudoheaders":
        """Prefix all header keys with a string.

        Args:
            prefix: The prefix to use.
            keep: Headers which should not be modified.

        Returns:
            A new Pseudoheaders dictionary.
        """
        new_header_list = []

        # Constructing a new pseudoheaders dictionary ensures we
        # consider the keep list to be case insensitive.
        keep_dict = self.__class__()
        if keep:
            keep_dict = self.__class__([(key, "Keeping") for key in keep])

        for key, value, sep in self._header_list:
            if keep_dict.get(key):
                new_header_list.append((key, value, sep))
            else:
                new_header_list.append((f"{prefix}{key}", value, sep))
        return self.__class__(new_header_list)

    def __getitem__(self, item: str) -> str:
        """Get a header value by name."""
        for key, value, _ in self._header_list:
            if key.lower() == item.lower():
                return value
        raise KeyError(item)

    def get(self, item: str, default: str = "") -> str:
        """Get a header value by name, or return a default value."""
        try:
            return self[item]
        except KeyError:
            return default

    def get_all(self, item: str) -> List[str]:
        """Get all header values matching name (case-insensitive)."""
        return [
            value
            for key, value, _ in self._header_list
            if key.lower() == item.lower()
        ]

    def as_dict(self) -> Dict[str, str]:
        """Get the dict of stored values."""
        return {key: value for key, value, _ in self._header_list}

    def __setitem__(self, key: str, value: str) -> None:
        """Add a header."""
        for item in self._header_list:
            if item[0].lower() == key.lower():
                item[1] = value
                return
        sep = "=" if key.upper() in ("BUG", "TEST") else ": "
        self._header_list.append([key, value, sep])

    def add_to_commit_message(self, commit_message: str) -> str:
        """Add our pseudoheaders to a commit message.

        Returns:
            The new commit message.
        """
        message_lines = commit_message.splitlines()

        if not message_lines:
            message_lines = ["NO COMMIT MESSAGE"]

        # Ensure exactly one blank line separating body and pseudoheaders.
        while not message_lines[-1].strip():
            message_lines.pop()

        message_lines.append("")

        for key, value, sep in self._header_list:
            message_lines.append(f"{key}{sep}{value}")
        return "".join(f"{line}\n" for line in message_lines)

    def __str__(self) -> str:
        return "\n".join(
            f"{key}{sep}{value}" for key, value, sep in self._header_list
        )

    def update(self, other: Union[dict, "Pseudoheaders"]) -> None:
        if isinstance(other, type(self)):
            found_keys = {k.lower() for k, _, _ in self._header_list}
            # pylint: disable=protected-access
            for key, value, sep in other._header_list:
                if key.lower() not in found_keys:
                    self._header_list.append([key, value, sep])
                else:
                    self[key] = value
        elif isinstance(other, dict):
            for key, value in other.items():
                self[key] = value
        else:
            raise TypeError(f"Other class has conflicting type({type(other)})")


class GerritInterface(Protocol):
    """Interface for actions on a Gerrit host."""

    def __init__(self, hostname: str) -> None: ...

    def find_pending_changes(
        self,
        project: str,
        branch: str,
        hashtags: Iterable[str] = (),
        subtree: Union[str, "os.PathLike[str]"] = "",
        exclude_paths: Iterable[str | "os.PathLike[str]"] = (),
    ) -> Tuple[Dict[str, GerritClInfo], Dict[str, GerritClInfo]]: ...

    def adjust_hashtags(
        self,
        change_id: str,
        remove_hashtags: list[str] | None = None,
        add_hashtags: list[str] | None = None,
    ) -> None: ...


class Gerrit:
    """Wrapper for actions on a Gerrit host."""

    def __init__(self, hostname: str) -> None:
        self.hostname = hostname

    @backoff(retries=5)
    def transact(
        self,
        url: str,
        method: str = "GET",
        params: Optional[List[tuple[str, str]]] = None,
        json_payload: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
    ):
        while True:
            r = requests.request(
                method, url, params=params, json=json_payload, headers=headers
            )
            if r.ok:
                break
            if r.status_code == requests.codes.too_many:
                time.sleep(1)
                continue
            r.raise_for_status()

        if not r.text:
            return None

        # Gerrit's JSON responses are prefixed with )]}'
        if r.text.startswith(")]}'\n"):
            return json.loads(r.text[5:])
        else:
            logger.error("Bad response from Gerrit: %r", r.text)
            raise ValueError("Unexpected JSON payload from Gerrit")

    def adjust_hashtags(
        self,
        change_id: str,
        remove_hashtags: list[str] | None = None,
        add_hashtags: list[str] | None = None,
    ):
        url = f"https://{self.hostname}/a/changes/{change_id}/hashtags"

        payload = {}
        if remove_hashtags:
            payload["remove"] = remove_hashtags
        if add_hashtags:
            payload["add"] = add_hashtags

        headers = {"Content-Type": "application/json; charset=UTF-8"}

        return self.transact(
            url=url, method="POST", json_payload=payload, headers=headers
        )

    def search(self, query: str) -> List[Dict[str, Any]]:
        """Do a query on Gerrit."""
        url = f"https://{self.hostname}/changes/"
        params = [
            ("q", query),
            ("o", "CURRENT_REVISION"),
            ("o", "CURRENT_COMMIT"),
            ("o", "COMMIT_FOOTERS"),
        ]
        return self.transact(url=url, params=params)

    def find_pending_changes(
        self,
        project: str,
        branch: str,
        hashtags: Iterable[str] = (),
        subtree: Union[str, "os.PathLike[str]"] = "",
        exclude_paths: Iterable[str | "os.PathLike[str]"] = (),
    ) -> Tuple[Dict[str, GerritClInfo], Dict[str, GerritClInfo]]:
        """Find pending changes previously opened by CopyBot on Gerrit.

        Args:
            project: Project name on Gerrit.
            branch: Branch name to search for changes.
            hashtags: Hashtags used to scope `status:abandoned` changes.
                Note that all `status:open` changes on the branch are
                returned regardless of the provided hashtags.
            subtree: Subtree path to scope search.
            exclude_paths: Paths to exclude from search.

        Returns:
            A dictionary mapping upstream commit hashes to their
            current Change-Id on Gerrit and their associated hashtags.
        """
        hashtag_terms = [
            f"hashtag:{hashtag}" for hashtag in hashtags if hashtag
        ]
        if hashtag_terms:
            hashtag_clause = " ".join(hashtag_terms)
            status_query = (
                f"(status:open or (status:abandoned {hashtag_clause}))"
            )
        else:
            status_query = "(status:open or status:abandoned)"
        query = [
            status_query,
            f"project:{project}",
            f"branch:{branch}",
        ]
        _, subtree_ext = os.path.splitext(subtree)
        if subtree and not subtree_ext:
            query.append(f"directory:{subtree}")
        if exclude_paths:
            for path in exclude_paths:
                _, path_ext = os.path.splitext(path)
                if not path_ext:
                    query.append(f"-directory:{path}")
        query_result = self.search(" ".join(query))
        pending_change_ids = {}
        abandoned_change_ids = {}
        for cl in query_result:
            change_id = cl.get("change_id")
            current_revision_hash = cl.get("current_revision")
            revisions = cl.get("revisions", {})
            if (
                not change_id
                or not current_revision_hash
                or current_revision_hash not in revisions
            ):
                continue
            current_revision_data = revisions[current_revision_hash]
            commit_message = current_revision_data["commit"]["message"]
            origin_rev_id = get_origin_rev_id(commit_message)
            rev_id = []
            if origin_rev_id:
                rev_id.append(origin_rev_id)
            else:
                for commit_hash in _COMMIT_HASH_PATTERN.finditer(
                    commit_message
                ):
                    rev_id.append(commit_hash.group(0))
            for rev in rev_id:
                if cl["status"] == "ABANDONED":
                    abandoned_change_ids[rev] = GerritClInfo(
                        change_id,
                        cl.get("hashtags", []).copy(),
                        current_revision_data["ref"],
                    )
                else:
                    pending_change_ids[rev] = GerritClInfo(
                        change_id,
                        cl.get("hashtags", []).copy(),
                        current_revision_data["ref"],
                    )
            if not rev_id:
                info = GerritClInfo(
                    change_id,
                    cl.get("hashtags", []).copy(),
                    current_revision_data["ref"],
                )
                if cl["status"] == "ABANDONED":
                    abandoned_change_ids[change_id] = info
                else:
                    pending_change_ids[change_id] = info
        return pending_change_ids, abandoned_change_ids


def generate_change_id() -> str:
    """Generate a Unique Change-Id."""
    return f"I{os.urandom(20).hex()}"


def get_change_id(commit_message: str) -> str:
    """Get the Change-Id from a commit message.

    Returns:
        The Change-Id if one was found, or None otherwise.
    """
    pseudoheaders, _ = Pseudoheaders.from_commit_message(commit_message)
    return pseudoheaders.get("Change-Id") or pseudoheaders.get(
        "Original-Change-Id"
    )


def get_origin_rev_id(commit_message: str) -> str:
    """Get the origin revision hash from a commit message.

    Returns:
        The revision hash if one was found, or None otherwise.
    """
    pseudoheaders, _ = Pseudoheaders.from_commit_message(commit_message)
    origin_revid = pseudoheaders.get("GitOrigin-RevId")
    if not origin_revid:
        origin_revid = pseudoheaders.get("Original-Commit-Id")
    if not origin_revid:
        match = _CHERRY_PICKED_FROM_PATTERN.search(commit_message)
        if match:
            origin_revid = match.group(1)
    return origin_revid
