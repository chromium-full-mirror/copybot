# Copyright 2022 The ChromiumOS Authors
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.

"""Unit tests for copybot.py module."""

import io
import json
import logging
import os
import pathlib
import shutil
import subprocess
import tempfile
from typing import Dict, Final, List, Tuple, Union
from unittest import mock

import copybot
import copybot_argparser
import gerrit
import kernel_cl_dispatch
import pytest


CHANGE_ID: Final[str] = "I657462dfcec2969cc00d2804922b71587094c87h"
REVISION: Final[str] = "deadbeef"
REMOTE_NAME: Final[str] = "origin"

PENDING_CHANGES = {
    REVISION: gerrit.GerritClInfo(change_id=CHANGE_ID, hashtags="", ref="REF")
}


def cons_default_upstream_config() -> copybot_argparser.UpstreamConfig:
    return copybot_argparser.UpstreamConfig(
        history_limit=250,
        history_starts_with="",
        url="https://chromium.googlesource.com/chromiumos/a",
        branch="main",
        subtree="",
        head_sha=REVISION,
        history_length=0,
        repo=GitRepoMock(),
        remote_name="upstream",
    )


def cons_default_downstream_config(
    remote_name: str = "downstream",
    repo: gerrit.GitRepoInterface | None = None,
    url: str = "https://chromium.googlesource.com/chromiumos/b",
    history_starts_with: str = REVISION,
    cl_dispatcher_history_starts_with: str = "219d54332a09e",
    is_local: bool = False,
) -> copybot_argparser.DownstreamConfig:
    return copybot_argparser.DownstreamConfig(
        history_limit=250,
        history_starts_with=history_starts_with,
        url=url,
        branch="main",
        subtree="",
        head_sha=REVISION,
        history_length=0,
        labels=["gerrit_label"],
        reviewers=[],
        ccs=["guy.fieri@example.com"],
        push_options=[],
        hashtags=["copybot_tag"],
        prepend_subject="",
        remove_subject_prefix="",
        insert_into_msg={},
        keep_pseudoheaders=[],
        limit=200,
        include_paths=[],
        is_local=is_local,
        repo=repo or GitRepoMock(),
        remote_name=remote_name,
        cl_dispatcher_history_starts_with=cl_dispatcher_history_starts_with,
    )


def cons_default_copybot_config() -> copybot_argparser.CopybotConfig:
    upstream_config = cons_default_upstream_config()
    downstream_config = cons_default_downstream_config()
    copybot_config = copybot_argparser.CopybotConfig(
        topic="copybot",
        json_out=pathlib.Path("json_out"),
        dry_run=False,
        filter_file_patterns=[],
        exclude_file_patterns=[],
        exclude_method="DROP",
        merge_conflict_behavior=gerrit.MergeConflictBehavior.SKIP,
        add_signed_off_by=False,
        filter_changes=True,
        skip_job_names=[],
        skip_author_emails=[],
        downstreams=[downstream_config],
        upstream=upstream_config,
        generate_config=False,
        config_file_path="test_path.ini",
        enable_kernel_cl_dispatcher=False,
        first_unmerged=False,
        add_pseudoheaders=[],
        ignore_change_id=False,
        gen_luci_jobs=False,
        commit_message_formatting=None,
        first_parent=True,
    )
    return copybot_config


def create_commit(
    path: pathlib.Path,
    repo: gerrit.GitRepo,
    filename_to_create: str,
    commit_msg: str | None = None,
) -> tuple[str, str]:
    commit_msg = commit_msg or f"CHROMIUM: Add {filename_to_create}"

    (path / filename_to_create).write_text(filename_to_create)
    repo.add([filename_to_create])
    repo.commit(message=commit_msg)
    commit_hash = repo.rev_parse()
    return commit_msg, commit_hash


class GitRepoMock:
    """GitRepo mock for testing purposes."""

    # Mocked methods to allow for call assertions
    add = None
    commit = None
    first_parent: bool = True

    def __init__(
        self,
        git_dir: Union[str, "os.PathLike[str]"] = "",
        first_parent: bool = True,
    ) -> None:
        self.git_dir = pathlib.Path(git_dir)
        self.first_parent = first_parent

        self.add = mock.Mock()
        self.commit = mock.Mock()

    def rev_parse(self, rev: str = "HEAD") -> str:
        del rev
        return REVISION

    def fetch(self, *unused_args, **unused_kwargs) -> str:
        return "fetched_commit_sha"

    def checkout(self, ref: str, *unused_args: str) -> None:
        del ref

    def log(self, *unused_args, **unused_kwargs) -> str:
        return "log_result"

    def log_raw(self, *unused_args) -> str:
        return "raw_log_result"

    def log_hashes(
        self,
        *unused_args,
        **unused_kwargs,
    ) -> List[str]:
        return [
            REVISION,
        ]

    def get_commit_message(self, rev: str = "HEAD") -> str:
        del rev
        return f"""Commit message

Change-Id: {CHANGE_ID}
"""

    def get_author_email(self, rev: str = "HEAD") -> str:
        del rev
        return "example@gmail.com"

    def get_author_name(self, rev: str = "HEAD") -> str:
        del rev
        return "Alan Turing"

    def get_subject(self, rev: str = "HEAD") -> str:
        del rev
        return "Commit subject"

    def commit_file_list(self, rev: str = "HEAD") -> List[str]:
        del rev
        return ["file.c"]

    def reword(self, *unused_args, **unused_kwargs) -> str:
        return "reworded_commit_sha"

    def filter_commit(self, *unused_args, **unused_kwargs):
        return "filter_commit_sha"

    def cherry_pick(
        self,
        *unused_args,
        **unused_kwargs,
    ) -> None:
        pass

    def push(self, *unused_args, **unused_kwargs) -> None:
        pass

    def reset_hard(self) -> None:
        pass

    def cherry_pick_abort(self) -> None:
        pass

    def get_cl_count(
        self,
        *unused_args,
        **unused_kwargs,
    ) -> int:
        return 1

    def add_remote(
        self,
        url: str,
        name: str,
    ) -> None:
        del url
        del name

    def ls_remote_branches(
        self,
        remote: str,
        pattern: str = "refs/heads/*",
    ) -> Dict[str, str]:
        del remote
        del pattern
        return {}

    def merge_base(
        self,
        rev1: str,
        rev2: str,
    ) -> str:
        del rev1
        del rev2
        return REVISION

    def is_merge_commit(
        self,
        rev: str,
    ) -> bool:
        del rev
        return False


class GerritMock:
    """Gerrit mock for testing purposes."""

    def __init__(self, hostname: str) -> None:
        self.hostname = hostname

    def find_pending_changes(
        self, *unused_args, **unused_kwargs
    ) -> Tuple[Dict[str, gerrit.GerritClInfo], Dict[str, gerrit.GerritClInfo]]:
        return PENDING_CHANGES, {}

    def adjust_hashtags(self, *unused_args, **unused_kwargs) -> None:
        return


@mock.patch("gerrit.GitRepo", GitRepoMock)
def test_parse_copybot_config_from_file(tmp_path):
    """Tests parsing a config from a file."""
    argv = ["--config", "tests/test_config.ini"]
    config = copybot_argparser.parse_copybot_config(tmp_path, argv)

    assert config.topic == "copybot-downstream"
    assert config.merge_conflict_behavior == gerrit.MergeConflictBehavior.STOP
    assert len(config.downstreams) == 1
    downstream = config.downstreams[0]
    assert (
        downstream.url
        == "https://chromium.googlesource.com/chromiumos/downstream"
    )
    assert downstream.branch == "main"
    assert downstream.subtree == "subtree"
    assert downstream.labels == [
        "Verified+1",
        "Bot-Commit+1",
        "Commit-Queue+2",
    ]
    assert downstream.reviewers == ["example@gmail.com"]
    assert downstream.push_options == [
        "uploadvalidator~skip",
        "nokeycheck",
    ]
    assert downstream.keep_pseudoheaders == ["Cq-Depend"]
    assert downstream.history_limit == 1000
    assert downstream.history_starts_with == "ebebebeb"

    upstream = config.upstream
    assert (
        upstream.url == "https://chromium.googlesource.com/chromiumos/upstream"
    )
    assert upstream.branch == "main"
    assert upstream.subtree == ""
    assert upstream.history_starts_with == "deadbeef"


@mock.patch("gerrit.GitRepo", GitRepoMock)
def test_parsing_all_commited_config_files():
    """Smoke-test parsing all config files that are in the repository."""
    config_dir = pathlib.Path(__file__).parent / "config"
    for config_file in config_dir.glob("**/*.ini"):
        if "config_manager" in str(config_file) or "group_config" in str(
            config_file
        ):
            # skip meta config files
            continue

        with tempfile.TemporaryDirectory() as tmp_dir:
            argv = ["--config", str(config_file)]
            try:
                copybot_argparser.parse_copybot_config(
                    pathlib.Path(tmp_dir), argv
                )
            except Exception as e:
                raise ValueError(
                    f"Could not parse config file {config_file}"
                ) from e


@mock.patch("gerrit.GitRepo", GitRepoMock)
def test_parse_copybot_config_from_file__downstreams(tmp_path):
    """Tests parsing a config from a file."""
    argv = ["--config", "tests/test_config_downstreams.ini"]
    config = copybot_argparser.parse_copybot_config(tmp_path, argv)

    assert config.topic == "multiple-downstreams"
    assert config.downstreams == [
        copybot_argparser.DownstreamConfig(
            history_limit=1000,
            history_starts_with="ebebebeb",
            url="https://chromium.googlesource.com/chromiumos/downstream1",
            branch="main1",
            subtree="subtree1",
            head_sha=None,
            history_length=0,
            repo=config.downstreams[0].repo,
            remote_name="first",
            labels=["Verified+1", "Bot-Commit+1", "Commit-Queue+2"],
            reviewers=["example@gmail.com"],
            ccs=[],
            push_options=["uploadvalidator~skip", "nokeycheck"],
            hashtags=[],
            prepend_subject="",
            remove_subject_prefix="",
            insert_into_msg={},
            keep_pseudoheaders=["Cq-Depend"],
            limit=200,
            include_paths=[],
            is_local=False,
            cl_dispatcher_history_starts_with="",
        ),
        copybot_argparser.DownstreamConfig(
            history_limit=500,
            history_starts_with="customhash123",
            url="https://android.googlesource.com/chromiumos/downstream2",
            branch="main2",
            subtree="subtree2",
            head_sha=None,
            history_length=0,
            repo=config.downstreams[1].repo,
            remote_name="second",
            labels=["Verified+1", "Bot-Commit+1", "Commit-Queue+2"],
            reviewers=["example@gmail.com"],
            ccs=[],
            push_options=["uploadvalidator~skip", "nokeycheck"],
            hashtags=[],
            prepend_subject="",
            remove_subject_prefix="",
            insert_into_msg={},
            keep_pseudoheaders=["Cq-Depend"],
            limit=200,
            include_paths=[],
            is_local=False,
            cl_dispatcher_history_starts_with="dispatcherhash123",
        ),
    ]


@mock.patch("gerrit.GitRepo", GitRepoMock)
def test_parse_copybot_config_from_file__downstreams_as_variable(tmp_path):
    """Tests parsing a config from a file."""
    argv = ["--config", "config/kernel/cl-dispatcher-staging.ini"]
    config = copybot_argparser.parse_copybot_config(tmp_path, argv)

    expected_downstreams = {
        d.remote_name: {"url": f"{d.url}:{d.branch}:{d.subtree}"}
        for d in config.downstreams
    }

    assert (
        expected_downstreams
        == kernel_cl_dispatch.KERNEL_CL_DISPATCHER_DOWNSTREAMS
    )


@mock.patch("copybot.push_changes_to_downstream")
def test_upload_updated_config(mock_push, copybot_config):
    """Test that upload_updated_config correctly commits the config file."""
    copybot_config.config_file_path = "path/to/my_config.ini"

    # Define the expected commit message
    expected_commit_msg = (
        "copybot: Update Config Files\n\n"
        "Auto generated CL by copybot.\n"
        "Update up/downstream history starts with hashes\n\n"
        "BUG=None\nTEST=CQ"
    )

    mock_repo = GitRepoMock()
    copybot.upload_updated_config(copybot_config, config_repo=mock_repo)

    mock_repo.add.assert_called_once_with(["path/to/my_config.ini"])
    mock_repo.commit.assert_called_once()
    actual_commit_msg = mock_repo.commit.call_args[0][0]
    assert actual_commit_msg.startswith(expected_commit_msg)
    assert "\nChange-Id: I" in actual_commit_msg

    # Check that the push was called with correct arguments
    mock_push.assert_called_once()
    called_args = mock_push.call_args[0]
    assert len(called_args) == 3

    called_config = called_args[0]
    called_downstream_config = called_args[1]
    called_skip_cq = called_args[2]

    assert called_config == copybot_config
    assert isinstance(
        called_downstream_config, copybot_argparser.DownstreamConfig
    )
    assert (
        called_downstream_config.url
        == "https://chromium.googlesource.com/copybot"
    )
    assert called_downstream_config.branch == "main"
    assert called_skip_cq is False


def test_prefix_pseudoheaders():
    """Test the .prefix() method of Pseudoheaders."""
    pseudoheaders = gerrit.Pseudoheaders(
        [
            ("Signed-off-by", "Alyssa P. Hacker <aphacker@example.org>"),
            ("CQ-DEPEND", "chromium:1234,chrome-internal:5678"),
        ]
    )

    new_pseudoheaders = pseudoheaders.prefix(keep=["Cq-Depend"])
    commit_message = new_pseudoheaders.add_to_commit_message("Some commit msg")
    assert (
        commit_message
        == """Some commit msg

Original-Signed-off-by: Alyssa P. Hacker <aphacker@example.org>
CQ-DEPEND: chromium:1234,chrome-internal:5678
"""
    )


class TestBackoffDecorator:
    """Tests for backoff decorator."""

    def test_success(self):
        """Test backoff decorator when function succeeds immediately."""
        mock_func = mock.Mock(return_value="success")
        decorated_func = gerrit.backoff(delay=0.1, retries=3)(mock_func)

        result = decorated_func()

        assert result == "success"
        mock_func.assert_called_once()

    def test_non_http_error(self):
        """Test backoff decorator when function raises non-HTTPError."""
        mock_func = mock.Mock(side_effect=ValueError("oops"))
        decorated_func = gerrit.backoff(delay=0.1, retries=3)(mock_func)

        with pytest.raises(ValueError):
            decorated_func()

        mock_func.assert_called_once()

    @mock.patch("time.sleep")
    def test_retry_then_success(self, mock_sleep):
        """Test backoff decorator when function fails then succeeds."""
        http_error = gerrit.requests.exceptions.HTTPError("HTTP Error")
        mock_func = mock.Mock(side_effect=[http_error, http_error, "success"])
        decorated_func = gerrit.backoff(delay=1, retries=3)(mock_func)

        result = decorated_func()

        assert result == "success"
        assert mock_func.call_count == 3
        assert mock_sleep.call_count == 2
        mock_sleep.assert_has_calls([mock.call(1), mock.call(2)])

    @mock.patch("time.sleep")
    def test_max_retries_reached(self, mock_sleep):
        """Test backoff decorator when function repeatedly raises HTTPError."""
        http_error = gerrit.requests.exceptions.HTTPError("HTTP Error")
        mock_func = mock.Mock(side_effect=http_error)
        decorated_func = gerrit.backoff(delay=1, retries=3)(mock_func)

        with pytest.raises(gerrit.requests.exceptions.HTTPError):
            decorated_func()

        assert mock_func.call_count == 3
        assert mock_sleep.call_count == 2


@pytest.mark.parametrize(
    ["exception", "expected", "warnings"],
    [
        (None, {}, ""),
        (Exception(), {"failure_reason": "FAILURE_UNKNOWN"}, ""),
        (
            gerrit.MergeConflictsError(commits=["deadbeef", "deadd00d"]),
            {
                "failure_reason": "FAILURE_MERGE_CONFLICTS",
                "merge_conflicts": [
                    {"hash": "deadbeef"},
                    {"hash": "deadd00d"},
                ],
            },
            "",
        ),
        (
            None,
            {
                "summary_markdown": "WARNING: gerrit limit 200",
            },
            "WARNING: gerrit limit 200",
        ),
    ],
)
def test_write_json_error(tmp_path, exception, expected, warnings):
    err_out = tmp_path / "err.json"
    copybot.write_json_error(err_out, exception, io.StringIO(warnings))
    assert json.loads(err_out.read_text()) == expected


@mock.patch("gerrit.GitRepo", GitRepoMock)
def test_main_raise_error(tmp_path):
    err_out = tmp_path / "err.json"
    with mock.patch(
        "copybot.run_copybot", side_effect=gerrit.PushError("failed to push")
    ):
        with pytest.raises(gerrit.PushError):
            copybot.main(
                argv=[
                    "--json-out",
                    str(err_out),
                    "--upstream-url",
                    "upstream",
                    "--downstream-url",
                    "downstream",
                ]
            )
    assert json.loads(err_out.read_text()) == {
        "failure_reason": "FAILURE_DOWNSTREAM_PUSH_ERROR",
    }


def test_run_copybot__smoke_test(copybot_config) -> None:
    with (tempfile.TemporaryDirectory("_patches") as patch_dir,):
        copybot.run_copybot(
            GerritMock,
            copybot_config,
            patch_dir,
        )


def test_parse_insert_into_msg():
    msg = ["1:Android Bringup: See http://go/android-fw-sync"]
    assert copybot_argparser.parse_insert_into_msg(msg) == {
        1: "Android Bringup: See http://go/android-fw-sync\n",
    }


def test_are_repos_related(copybot_config) -> None:
    assert copybot.are_repos_related(
        copybot_config.upstream, copybot_config.downstreams[0]
    )


def test_get_downstreamed_list(copybot_config) -> None:
    downstreamed_revs = copybot.get_downstreamed_list(
        copybot_config,
        copybot_config.downstreams[0],
        upstream_change_ids={},
    )
    assert downstreamed_revs == [REVISION]


def test_fetch_upstream_change_ids() -> None:
    assert copybot.fetch_upstream_change_ids(GitRepoMock(), [REVISION]) == {
        CHANGE_ID: REVISION
    }


def test_is_copybot_job_skipped(copybot_config) -> None:
    assert not copybot.is_copybot_job_skipped(copybot_config, REVISION)


def test_find_commits_to_copy(copybot_config):
    assert copybot.find_commits_to_copy(
        copybot_config,
        copybot_config.upstream,
        copybot_config.downstreams[0],
        PENDING_CHANGES,
    ) == ([REVISION], {REVISION: ["file.c"]}, {REVISION: []}, [], True, [])


def test_get_downstreamed_list__mapped_changed_id(copybot_config) -> None:
    downstreamed_revs = copybot.get_downstreamed_list(
        copybot_config,
        copybot_config.downstreams[0],
        upstream_change_ids={CHANGE_ID: "deadc0de"},
        include_change_id=True,
    )
    assert downstreamed_revs == [REVISION, "deadc0de"]


def test_rewrite_commit_message(copybot_config) -> None:
    reworded_message, updated_author = copybot.rewrite_commit_message(
        REVISION,
        copybot_config.upstream,
        copybot_config.downstreams[0],
        change_id=CHANGE_ID,
    )
    expected_commit_message = f"""Commit message

Change-Id: {CHANGE_ID}
GitOrigin-RevId: {REVISION}
"""
    expected_author = "Alan Turing<example@gmail.com-copybot-pick>"

    assert reworded_message == expected_commit_message
    assert updated_author == expected_author


def test_rewrite_commit_message_with_placeholders(copybot_config) -> None:
    copybot_config.downstreams[0].insert_into_msg = {
        1: "Cherry-pick of {UPSTREAM_HASH}",
    }
    copybot_config.downstreams[0].prepend_subject = (
        "[Subject Prefix Authored by {UPSTREAM_AUTHOR_NAME}] "
    )

    reworded_message, updated_author = copybot.rewrite_commit_message(
        REVISION,
        copybot_config.upstream,
        copybot_config.downstreams[0],
        change_id=CHANGE_ID,
        additional_pseudoheaders=[
            "Upstream-Author: {UPSTREAM_AUTHOR_NAME} <{UPSTREAM_AUTHOR_EMAIL}>"
        ],
    )

    expected_commit_message = (
        f"[Subject Prefix Authored by Alan Turing] Commit message\n"
        f"Cherry-pick of {REVISION}\n"
        "\n"
        f"Change-Id: {CHANGE_ID}\n"
        f"GitOrigin-RevId: {REVISION}\n"
        "Upstream-Author: Alan Turing <example@gmail.com>\n"
    )
    expected_author = "Alan Turing<example@gmail.com-copybot-pick>"

    assert reworded_message == expected_commit_message
    assert updated_author == expected_author


def test_rewrite_commit_message_with_negative_index(copybot_config) -> None:
    copybot_config.downstreams[0].insert_into_msg = {
        -1: "Appended at EOF with {UPSTREAM_HASH}",
    }

    reworded_message, updated_author = copybot.rewrite_commit_message(
        REVISION,
        copybot_config.upstream,
        copybot_config.downstreams[0],
        change_id=CHANGE_ID,
    )

    expected_commit_message = f"""Commit message

Appended at EOF with {REVISION}

Change-Id: {CHANGE_ID}
GitOrigin-RevId: {REVISION}
"""
    expected_author = "Alan Turing<example@gmail.com-copybot-pick>"

    assert reworded_message == expected_commit_message
    assert updated_author == expected_author


def test_rewrite_commit_message_remove_prefix(copybot_config) -> None:
    copybot_config.downstreams[0].remove_subject_prefix = "Commit "
    reworded_message, updated_author = copybot.rewrite_commit_message(
        REVISION,
        copybot_config.upstream,
        copybot_config.downstreams[0],
        change_id=CHANGE_ID,
    )
    expected_commit_message = f"""message

Change-Id: {CHANGE_ID}
GitOrigin-RevId: {REVISION}
"""
    expected_author = "Alan Turing<example@gmail.com-copybot-pick>"

    assert reworded_message == expected_commit_message
    assert updated_author == expected_author


def test_rewrite_commit_message_remove_prefix_and_prepend(
    copybot_config,
) -> None:
    copybot_config.downstreams[0].remove_subject_prefix = "Commit "
    copybot_config.downstreams[0].prepend_subject = "[PREFIX] "
    reworded_message, updated_author = copybot.rewrite_commit_message(
        REVISION,
        copybot_config.upstream,
        copybot_config.downstreams[0],
        change_id=CHANGE_ID,
    )
    expected_commit_message = f"""[PREFIX] message

Change-Id: {CHANGE_ID}
GitOrigin-RevId: {REVISION}
"""
    expected_author = "Alan Turing<example@gmail.com-copybot-pick>"

    assert reworded_message == expected_commit_message
    assert updated_author == expected_author


def test_rewrite_commit_message_chromeos_to_android(copybot_config) -> None:
    input_message = f"""CHROMIUM: Commit message

BUG=b:123
TEST=did some tests
Change-Id: {CHANGE_ID}
"""

    downstream = copybot_config.downstreams[0]
    downstream.url = "https://arsp.googlesource.com/kernel/common"
    downstream.repo.get_commit_message = mock.Mock(return_value=input_message)
    reworded_message, updated_author = copybot.rewrite_commit_message(
        REVISION,
        copybot_config.upstream,
        downstream,
        change_id=CHANGE_ID,
        commit_message_formatting=(
            copybot_argparser.CommitMessageFormat.CHROMEOS_TO_ANDROID
        ),
    )
    expected_author = "Alan Turing<example@gmail.com-copybot-pick>"
    expected_commit_message = f"""ANDROID: Commit message

Bug: b:123
Test: did some tests
Original-Change-Id: {CHANGE_ID}
GitOrigin-RevId: {REVISION}
Change-Id: {CHANGE_ID}
Signed-off-by: {expected_author}
"""

    assert reworded_message == expected_commit_message
    assert updated_author == expected_author


def test_get_push_refspec(copybot_config) -> None:
    assert copybot.get_push_refspec(
        copybot_config, copybot_config.downstreams[0], skip_cq=False
    ) == (
        "HEAD:refs/for/main%ready,l=gerrit_label,"
        "cc=guy.fieri@example.com,t=copybot,t=copybot_tag"
    )


def test_is_server_gob(copybot_config) -> None:
    assert copybot.is_server_gob(copybot_config.downstreams[0].url)
    assert copybot.is_server_gob(copybot_config.upstream.url)
    assert not copybot.is_server_gob(
        "https://github.com/coq-community/coq-tricks"
    )
    assert copybot.is_server_gob(
        "https://android.googlesource.com/kernel/common"
    )
    assert copybot.is_server_gob(
        "https://partner-android.googlesource.com/kernel/common"
    )
    assert copybot.is_server_gob(
        "https://android-review.googlesource.com/c/kernel/common/+/2000000"
    )
    assert copybot.is_server_gob(
        "https://partner-android-review.googlesource.com"
        "/c/kernel-desktop/private/desktop-google/+/20000"
    )


def test_fetch_history_length(copybot_config) -> None:
    cl_count = 1
    assert (
        copybot.fetch_history_length(copybot_config.downstreams[0], "location")
        == cl_count + 1
    )


def test_find_pending_change_at_bottom_of_stack(copybot_config):
    pending_rev, cl_count = copybot.find_pending_change_at_bottom_of_stack(
        copybot_skip_cls=[],
        commits_to_copy=[REVISION],
        pending_changes=PENDING_CHANGES,
        config=copybot_config,
        downstream=copybot_config.downstreams[0],
    )
    assert (pending_rev, cl_count) == (REVISION, 1)


def test_checkout_downstream_repo__all_pending(copybot_config) -> None:
    with pytest.raises(copybot.NothingToDo):
        copybot.checkout_downstream_repo(
            copybot_config.downstreams[0],
            commits_to_copy=[REVISION],
            pending_changes=PENDING_CHANGES,
            cl_count=1,
            pending_rev=REVISION,
        )


@mock.patch.object(GitRepoMock, "fetch")
def test_checkout_downstream_repo_fetches_from_repo(
    repo_fetch, copybot_config
) -> None:
    copybot.checkout_downstream_repo(
        copybot_config.downstreams[0],
        commits_to_copy=[REVISION],
        pending_changes=PENDING_CHANGES,
        cl_count=2,
        pending_rev=REVISION,
    )
    repo_fetch.assert_called_with(copybot_config.downstreams[0].url, "REF")


@mock.patch.object(GitRepoMock, "push")
def test_push_changes_to_downstream(repo_push, copybot_config) -> None:
    copybot.push_changes_to_downstream(
        copybot_config,
        copybot_config.downstreams[0],
        skip_cq=False,
    )
    push_refspec = (
        "HEAD:refs/for/main%ready,l=gerrit_label,"
        "cc=guy.fieri@example.com,t=copybot,t=copybot_tag"
    )
    repo_push.assert_called_with(
        copybot_config.downstreams[0].url,
        push_refspec,
        options=copybot_config.downstreams[0].push_options,
    )


class TestGenerateConfig:
    """Tests for generate_config function."""

    CONFIG_FILE_PATH = "./config/coreboot/main.ini"

    def setup_method(self):
        """Set up for test cases, create a temporary directory"""
        # pylint: disable=attribute-defined-outside-init
        self.temp_dir = tempfile.mkdtemp()
        self.config_file = os.path.join(self.temp_dir, "test_config.cfg")

    def teardown_method(self):
        """Tear down after test cases, remove the temporary directory"""
        if self.temp_dir:
            shutil.rmtree(self.temp_dir)

    def test_config_string_argument(self) -> None:
        """Test with an invalid string argument."""
        with pytest.raises(SystemExit):
            copybot_argparser.generate_config(
                [
                    "--generate-config",
                    self.config_file,
                    "--some-string",
                    "another_string",
                ]
            )
            assert not os.path.exists(self.config_file)

    def test_config_argument(self) -> None:
        """Test that config argument is not written."""

        with open(self.CONFIG_FILE_PATH, "r", encoding="utf-8") as f:
            expected_content = f.read()

        copybot_argparser.generate_config(
            [
                "--generate-config",
                self.config_file,
                "--config",
                self.CONFIG_FILE_PATH,
            ]
        )
        with open(self.config_file, "r", encoding="utf-8") as f:
            generated_content = f.read()

        assert generated_content == expected_content

    def test_config_command_line_args(self) -> None:
        """Test that the generated config file path is correct."""
        copybot_argparser.generate_config(
            [
                "--generate-config",
                self.config_file,
                "--label",
                "copybot-downstream",
                "--upstream-url",
                "upstream",
                "--downstream-url",
                "downstream",
            ]
        )
        assert os.path.exists(self.config_file)
        with open(self.config_file, "r", encoding="utf-8") as f:
            content = f.read()
        assert content == (
            '[copybot]\nlabel = ["copybot-downstream"]\n'
            'upstream-url = "upstream"\ndownstream-url = "downstream"\n'
        )

    def test_config_default_not_written(self) -> None:
        """Test that the generated config file does not contain defaults."""
        copybot_argparser.generate_config(
            [
                "--generate-config",
                self.config_file,
                "--label",
                "copybot-downstream",
                "--limit",
                "200",
                "--upstream-url",
                "upstream",
                "--downstream-url",
                "downstream",
            ]
        )
        assert os.path.exists(self.config_file)
        with open(self.config_file, "r", encoding="utf-8") as f:
            content = f.read()
        assert content == (
            '[copybot]\nlabel = ["copybot-downstream"]\n'
            'upstream-url = "upstream"\ndownstream-url = "downstream"\n'
        )

    def test_config_file_path(self) -> None:
        """Test that the generated config file path is correct."""
        copybot_argparser.generate_config(
            [
                "--generate-config",
                self.config_file,
                "--upstream-url",
                "upstream",
                "--downstream-url",
                "downstream",
            ]
        )
        assert os.path.exists(self.config_file)
        with open(self.config_file, "r", encoding="utf-8") as f:
            content = f.read()
        assert content == (
            '[copybot]\nupstream-url = "upstream"\n'
            'downstream-url = "downstream"\n'
        )

    def test_config_existing_directory(self) -> None:
        """Test that it works correctly when the directory already exists."""
        os.makedirs(os.path.dirname(self.config_file), exist_ok=True)
        copybot_argparser.generate_config(
            [
                "--generate-config",
                self.config_file,
                "--upstream-url",
                "upstream",
                "--downstream-url",
                "downstream",
            ]
        )
        with open(self.config_file, "r", encoding="utf-8") as f:
            content = f.read()
        assert content == (
            '[copybot]\nupstream-url = "upstream"\n'
            'downstream-url = "downstream"\n'
        )

    def test_config_without_upstream_url(self) -> None:
        """Test that generate config fails without upstream url."""
        with pytest.raises(SystemExit):
            copybot_argparser.generate_config(
                [
                    "--generate-config",
                    self.config_file,
                    "--downstream-url",
                    "downstream",
                ]
            )

    def test_config_without_downstream_url(self) -> None:
        """Test that generate config fails without downstream url."""
        with pytest.raises(SystemExit):
            copybot_argparser.generate_config(
                [
                    "--generate-config",
                    self.config_file,
                    "--upstream-url",
                    "upstream",
                ]
            )

    def test_generate_config_commit_message_formatting_no_quotes(self) -> None:
        """Test that commit_message_formatting is generated without quotes."""
        copybot_argparser.generate_config(
            [
                "--generate-config",
                self.config_file,
                "--upstream-url",
                "https://upstream.repo.git:main:",
                "--downstream-url",
                "https://downstream.repo.git:main:",
                "--commit-message-formatting",
                "chromeos_to_android",
            ]
        )
        with open(self.config_file, "r", encoding="utf-8") as f:
            content = f.read()
        assert "commit-message-formatting = chromeos_to_android\n" in content
        # Ensure it parses back cleanly
        argv = ["--config", self.config_file]
        config = copybot_argparser.parse_copybot_config(
            pathlib.Path(self.temp_dir), argv
        )
        assert (
            config.commit_message_formatting
            == copybot_argparser.CommitMessageFormat.CHROMEOS_TO_ANDROID
        )

    def test_parse_commit_message_formatting_with_quotes(self) -> None:
        """Test parsing commit-message-formatting with quotes from ini."""
        ini_path = os.path.join(self.temp_dir, "quoted.ini")
        with open(ini_path, "w", encoding="utf-8") as f:
            f.write(
                "[copybot]\n"
                'upstream-url = "https://upstream.git:main:"\n'
                'downstream-url = "https://downstream.git:main:"\n'
                'commit-message-formatting = "chromeos_to_android"\n'
            )
        config = copybot_argparser.parse_copybot_config(
            pathlib.Path(self.temp_dir), ["--config", ini_path]
        )
        assert (
            config.commit_message_formatting
            == copybot_argparser.CommitMessageFormat.CHROMEOS_TO_ANDROID
        )

    def test_parse_choices_with_quotes(self) -> None:
        """Test parsing arguments with choices when quoted in ini."""
        ini_path = os.path.join(self.temp_dir, "quoted_choices.ini")
        with open(ini_path, "w", encoding="utf-8") as f:
            f.write(
                "[copybot]\n"
                'upstream-url = "https://upstream.git:main:"\n'
                'downstream-url = "https://downstream.git:main:"\n'
                'exclude-method = "FILTER"\n'
                'merge-conflict-behavior = "ALLOW_CONFLICT"\n'
                'commit-message-formatting = "chromeos_to_android"\n'
            )
        config = copybot_argparser.parse_copybot_config(
            pathlib.Path(self.temp_dir), ["--config", ini_path]
        )
        assert config.exclude_method == "FILTER"
        assert (
            config.merge_conflict_behavior
            == gerrit.MergeConflictBehavior.ALLOW_CONFLICT
        )
        assert (
            config.commit_message_formatting
            == copybot_argparser.CommitMessageFormat.CHROMEOS_TO_ANDROID
        )

    def test_config_downstreams(self) -> None:
        """Test that parsing downstream dictionaries behave as expected."""
        config_file_path = "./tests/test_config_downstreams.ini"

        with open(config_file_path, "r", encoding="utf-8") as f:
            expected_content = f.read()

        copybot_argparser.generate_config(
            [
                "--generate-config",
                self.config_file,
                "--config",
                config_file_path,
            ]
        )
        with open(self.config_file, "r", encoding="utf-8") as f:
            generated_content = f.read()

        assert generated_content == expected_content

    def test_update_downstream_history_starts_with(self) -> None:
        """Test that history-starts-with is updated in the config file."""
        test_config_path = "tests/test_config.ini"
        new_hash = "new_hash"

        copybot_argparser.generate_config(
            [
                "--config",
                test_config_path,
                "--generate-config",
                self.config_file,
                "--downstream-history-starts-with",
                new_hash,
            ]
        )

        with open(self.config_file, "r", encoding="utf-8") as f:
            updated_content = f.read()

        assert (
            f'downstream-history-starts-with = "{new_hash}"' in updated_content
        )
        assert (
            'downstream-history-starts-with = "ebebebeb"' not in updated_content
        )
        # Check that other values are still present
        assert 'upstream-history-starts-with = "deadbeef"' in updated_content
        assert 'topic = "copybot-downstream"' in updated_content

    def test_update_multiple_downstream_history_starts_with(self) -> None:
        """Test updating history-starts-with for multiple downstreams."""
        test_config_path = "tests/test_config_downstreams.ini"

        # Parse the initial config
        config = copybot_argparser.parse_copybot_config(
            pathlib.Path(self.temp_dir),
            argv=["--config", test_config_path],
        )

        # Simulate updating the history-starts-with for specific downstreams
        for ds in config.downstreams:
            if ds.remote_name == "first":
                ds.history_starts_with = "new_hash_first"
            elif ds.remote_name == "second":
                ds.history_starts_with = "new_hash_second"
                ds.history_limit = 400

        update_config_args = [
            "--config",
            test_config_path,
            "--generate-config",
            self.config_file,
        ]

        # Re-generate the config with updated downstream objects
        copybot_argparser.generate_config(
            update_config_args, config.downstreams
        )

        with open(self.config_file, "r", encoding="utf-8") as f:
            updated_content = f.read()

        first_downstream = """\
{'first': {'url': \
'https://chromium.googlesource.com/chromiumos/downstream1:main1:subtree1', \
'history-starts-with': 'new_hash_first', \
'history-limit': 1000}\
"""
        second_downstream = """\
'second': {'url': \
'https://android.googlesource.com/chromiumos/downstream2:main2:subtree2', \
'history-starts-with': 'new_hash_second', \
'cl-dispatcher-history-starts-with': 'dispatcherhash123', \
'history-limit': 400}\
"""
        assert first_downstream in updated_content
        assert second_downstream in updated_content

        # Ensure the global vars are still present and unchanged
        assert 'downstream-history-starts-with = "ebebebeb"' in updated_content
        assert 'upstream-history-starts-with = "deadbeef"' in updated_content


class TestCopyBotIntegration:
    """Integration tests for the Copybot."""

    @pytest.fixture
    def git_repos(self, tmp_path):
        """Creates upstream and downstream git repos for integration testing."""
        upstream_path = tmp_path / "upstream"
        downstream_path = tmp_path / "downstream"
        upstream_path.mkdir()
        downstream_path.mkdir()

        # Use the actual git repositories
        upstream_repo = gerrit.GitRepo(upstream_path)
        downstream_repo = gerrit.GitRepo(downstream_path)

        _, common_ancestor_hash = create_commit(
            upstream_path, upstream_repo, "initial_commit"
        )
        commit1_msg, commit1_hash = create_commit(
            upstream_path, upstream_repo, "feature_a"
        )
        commit2_msg, commit2_hash = create_commit(
            upstream_path, upstream_repo, "feature_b"
        )

        # Setup downstream repo to start from the common ancestor
        downstream_repo.add_remote(name=REMOTE_NAME, url=str(upstream_path))
        downstream_repo.fetch(REMOTE_NAME)
        downstream_repo.checkout(common_ancestor_hash)
        downstream_repo.checkout("main", "-b")

        return {
            "upstream_path": upstream_path,
            "downstream_path": downstream_path,
            "upstream_repo": upstream_repo,
            "downstream_repo": downstream_repo,
            "commits_to_copy": [commit1_hash, commit2_hash],
            "commit_messages": [commit1_msg, commit2_msg],
            "common_ancestor_hash": common_ancestor_hash,
        }

    @mock.patch("copybot.upload_updated_config")
    def test_copybot_e2e(self, mock_upload_config, git_repos, copybot_config):
        """Tests a standard run of the copybot script."""
        copybot_config.dry_run = True

        copybot_config.upstream.repo = git_repos["upstream_repo"]
        copybot_config.upstream.url = str(git_repos["upstream_path"])
        copybot_config.upstream.history_starts_with = git_repos[
            "common_ancestor_hash"
        ]

        downstream_config = copybot_config.downstreams[0]
        downstream_config.repo = git_repos["downstream_repo"]
        downstream_config.url = str(git_repos["downstream_path"])
        downstream_config.history_starts_with = git_repos[
            "common_ancestor_hash"
        ]
        downstream_config.is_local = True

        # Run copybot
        with tempfile.TemporaryDirectory("_patches_e2e") as patch_dir:
            copybot.run_copybot(GerritMock, copybot_config, patch_dir)

        # Ensure config is not updated in this test
        mock_upload_config.assert_not_called()

        # Take git log of downstream repo
        log_hashes = git_repos["downstream_repo"].log_hashes(
            revision_range="HEAD"
        )
        log_hashes.reverse()  # Order from oldest to newest

        assert len(log_hashes) == 3, "There should be exactly 3 commits"
        assert (
            log_hashes[0] == git_repos["common_ancestor_hash"]
        ), "The log should start with the initial commit"

        # Check the first copied commit
        msg1 = git_repos["downstream_repo"].get_commit_message(log_hashes[1])
        origin_rev1 = gerrit.get_origin_rev_id(msg1)
        change_id1 = gerrit.get_change_id(msg1)
        assert origin_rev1 == git_repos["commits_to_copy"][0]
        assert change_id1, "A new Change-Id should have been generated"
        assert git_repos["commit_messages"][0].strip() in msg1

        # Check the second copied commit
        msg2 = git_repos["downstream_repo"].get_commit_message(log_hashes[2])
        origin_rev2 = gerrit.get_origin_rev_id(msg2)
        change_id2 = gerrit.get_change_id(msg2)
        assert origin_rev2 == git_repos["commits_to_copy"][1]
        assert change_id2, "A new Change-Id should have been generated"
        assert git_repos["commit_messages"][1].strip() in msg2

        assert change_id1 != change_id2, "Change-Ids should be unique"

    @pytest.fixture
    def git_repos_for_filtering(self, tmp_path):
        """Creates repos for testing file filtering."""
        upstream_path = tmp_path / "upstream"
        downstream_path = tmp_path / "downstream"
        upstream_path.mkdir()
        downstream_path.mkdir()

        upstream_repo = gerrit.GitRepo(upstream_path)
        downstream_repo = gerrit.GitRepo(downstream_path)

        _, common_ancestor_hash = create_commit(
            upstream_path, upstream_repo, "initial_commit"
        )

        # Create a commit that modifies one file to be kept and one file
        # to be filtered out.
        (upstream_path / "src").mkdir()
        (upstream_path / "docs").mkdir()
        (upstream_path / "src" / "feature.c").write_text(
            "int main() { return 0; }"
        )
        (upstream_path / "docs" / "guide.md").write_text("# Documentation")
        upstream_repo.add(["."])
        upstream_repo.commit(message="CHROMIUM: Add new feature with docs")
        commit_hash = upstream_repo.rev_parse()

        # Setup downstream repo
        downstream_repo.add_remote(name=REMOTE_NAME, url=str(upstream_path))
        downstream_repo.fetch(REMOTE_NAME)
        downstream_repo.checkout(common_ancestor_hash)
        downstream_repo.checkout("main", "-b")

        return {
            "upstream_repo": upstream_repo,
            "downstream_repo": downstream_repo,
            "commit_to_copy": commit_hash,
            "common_ancestor_hash": common_ancestor_hash,
        }

    @mock.patch("copybot.upload_updated_config")
    def test_copybot_e2e_with_file_filtering(
        self, mock_upload_config, git_repos_for_filtering, copybot_config
    ):
        """Tests that files can be filtered out of a commit."""
        git_repos = git_repos_for_filtering
        copybot_config.dry_run = True
        copybot_config.filter_file_patterns = [r"docs/.*"]

        copybot_config.upstream.repo = git_repos["upstream_repo"]
        copybot_config.upstream.url = str(git_repos["upstream_repo"].git_dir)
        copybot_config.upstream.history_starts_with = git_repos[
            "common_ancestor_hash"
        ]

        downstream_config = copybot_config.downstreams[0]
        downstream_config.repo = git_repos["downstream_repo"]
        downstream_config.url = str(git_repos["downstream_repo"].git_dir)
        downstream_config.history_starts_with = git_repos[
            "common_ancestor_hash"
        ]
        downstream_config.is_local = True

        # Run copybot
        with tempfile.TemporaryDirectory("_patches_e2e_filter") as patch_dir:
            copybot.run_copybot(GerritMock, copybot_config, patch_dir)

        # Ensure config is not updated in this test
        mock_upload_config.assert_not_called()

        # Take git log of downstream repo
        log_hashes = git_repos["downstream_repo"].log_hashes()
        log_hashes.reverse()

        assert len(log_hashes) == 2, "There should be exactly 2 commits"
        assert (
            log_hashes[0] == git_repos["common_ancestor_hash"]
        ), "The log should start with the initial commit"

        new_commit_hash = log_hashes[1]
        new_msg = git_repos["downstream_repo"].get_commit_message(
            new_commit_hash
        )

        # Verify the commit message includes the skipped file pseudoheader
        assert "CopyBot-Skipped-File: docs/guide.md" in new_msg

        # Verify that only the unfiltered file was part of the new commit
        changed_files = git_repos["downstream_repo"].commit_file_list(
            new_commit_hash
        )
        assert "src/feature.c" in changed_files
        assert "docs/guide.md" not in changed_files
        assert (
            len(changed_files) == 1
        ), "Only one file should have been committed"

        # Verify the origin revision ID is correct
        origin_rev = gerrit.get_origin_rev_id(new_msg)
        assert origin_rev == git_repos["commit_to_copy"]


@mock.patch("gerrit.GitRepo", GitRepoMock)
def test_first_parent_config(tmp_path):
    """Test first-parent flag parsing from CLI and INI."""
    base_args = [
        "--upstream-url",
        "https://example.com/upstream:main:",
        "--downstream-url",
        "https://example.com/downstream:main:",
    ]
    # Default is True
    config = copybot_argparser.parse_copybot_config(tmp_path, base_args)
    assert config.first_parent is True

    # CLI --no-first-parent
    config = copybot_argparser.parse_copybot_config(
        tmp_path, base_args + ["--no-first-parent"]
    )
    assert config.first_parent is False

    # CLI --first-parent
    config = copybot_argparser.parse_copybot_config(
        tmp_path, base_args + ["--first-parent"]
    )
    assert config.first_parent is True

    # INI first-parent = false
    ini_file = tmp_path / "test_fp.ini"
    ini_file.write_text(
        "[copybot]\n"
        "upstream-url = https://example.com/upstream:main:\n"
        "downstream-url = https://example.com/downstream:main:\n"
        "first-parent = false\n"
    )
    config = copybot_argparser.parse_copybot_config(
        tmp_path, ["--config", str(ini_file)]
    )
    assert config.first_parent is False


def test_git_repo_first_parent_commands(tmp_path):
    """Test that GitRepo commands use --first-parent appropriately."""
    repo_true = gerrit.GitRepo(tmp_path, first_parent=True)
    with mock.patch.object(repo_true, "_run_git") as mock_run:
        mock_run.return_value.stdout = "1\n"
        repo_true.log(revision_range="HEAD")
        args = mock_run.call_args[0]
        assert "--first-parent" in args
        assert "--topo-order" not in args

        mock_run.reset_mock()
        repo_true.get_cl_count("revA", "revB")
        args = mock_run.call_args[0]
        assert "--first-parent" in args

    repo_false = gerrit.GitRepo(tmp_path, first_parent=False)
    with mock.patch.object(repo_false, "_run_git") as mock_run:
        mock_run.return_value.stdout = "1\n"
        repo_false.log(revision_range="HEAD")
        args = mock_run.call_args[0]
        assert "--first-parent" not in args
        assert "--topo-order" in args

        mock_run.reset_mock()
        repo_false.get_cl_count("revA", "revB")
        args = mock_run.call_args[0]
        assert "--first-parent" not in args


def test_cherry_pick_empty_merge_commit_no_warning_logged(tmp_path, caplog):
    """Test that cherry-picking an empty merge commit logs no warnings."""
    # pylint: disable=protected-access
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    patch_dir = tmp_path / "patches"
    patch_dir.mkdir()

    repo = gerrit.GitRepo(repo_dir)
    repo._run_git("config", "user.email", "test@example.com")
    repo._run_git("config", "user.name", "Test User")

    # Create base commit in subtree
    subtree = repo_dir / "sub"
    subtree.mkdir()
    (subtree / "file.txt").write_text("base\n")
    repo.add(["sub"], stage=True)
    base_rev = repo.commit("base commit")

    # Create branch commit modifying file.txt
    repo._run_git("checkout", "-b", "branch")
    (subtree / "file.txt").write_text("branch change\n")
    repo.add(["sub"], stage=True)
    branch_rev = repo.commit("branch commit")

    # Switch back to main and merge branch (--no-ff creates a merge commit)
    repo._run_git("checkout", "-B", "main", base_rev)
    repo._run_git("merge", "--no-ff", branch_rev, "-m", "Merge branch")
    merge_rev = repo.rev_parse("HEAD")

    # Reset working tree to branch_rev (simulating downstream already having
    # branch_rev).
    repo._run_git("checkout", "-b", "downstream", branch_rev)

    with caplog.at_level(logging.WARNING):
        with pytest.raises(gerrit.EmptyCommitError):
            repo.cherry_pick(
                merge_rev,
                patch_dir=patch_dir,
                downstream_subtree="sub",
            )

    assert not caplog.records


def test_get_origin_rev_id_cherry_picked_from() -> None:
    """Test extracting origin rev from (cherry picked from commit ...) line."""
    sha = "3864f9402b9694f398ef86d8aa226504731e8660"
    msg = (
        "Subject\n\nBody\n\n"
        f"Change-Id: {CHANGE_ID}\n"
        f"(cherry picked from commit {sha})\n"
    )
    assert gerrit.get_origin_rev_id(msg) == sha


def test_get_change_id_fallback_original() -> None:
    """Test get_change_id falls back to Original-Change-Id."""
    msg = f"Subject\n\nOriginal-Change-Id: {CHANGE_ID}\n"
    assert gerrit.get_change_id(msg) == CHANGE_ID


def test_fetch_upstream_change_ids_zero_limit_means_unlimited() -> None:
    """Test fetch_upstream_change_ids with limit=0 indexes all commits."""
    repo = GitRepoMock()
    res = copybot.fetch_upstream_change_ids(repo, [REVISION], limit=0)
    assert res == {CHANGE_ID: REVISION}


def test_find_commits_to_copy_skips_matching_change_id(copybot_config) -> None:
    """Test find_commits_to_copy skips commits downstreamed by Change-Id."""
    upstream_rev = "1111111111111111111111111111111111111111"
    downstream_rev = "2222222222222222222222222222222222222222"
    copybot_config.upstream.repo.log_hashes = mock.Mock(
        return_value=[upstream_rev]
    )
    copybot_config.downstreams[0].repo.log_hashes = mock.Mock(
        return_value=[downstream_rev]
    )
    commits_to_copy, *_ = copybot.find_commits_to_copy(
        copybot_config,
        copybot_config.upstream,
        copybot_config.downstreams[0],
        include_change_id=True,
    )
    assert not commits_to_copy


def test_find_commits_to_copy_skips_abandoned_change_id(copybot_config) -> None:
    """Test find_commits_to_copy skips commits with abandoned Change-Id."""
    upstream_rev = "1111111111111111111111111111111111111111"
    other_rev = "3333333333333333333333333333333333333333"
    copybot_config.upstream.repo.log_hashes = mock.Mock(
        return_value=[upstream_rev]
    )
    copybot_config.downstreams[0].repo.log_hashes = mock.Mock(return_value=[])
    abandoned = {
        other_rev: gerrit.GerritClInfo(
            change_id=CHANGE_ID, hashtags="", ref="REF"
        )
    }
    commits_to_copy, *_ = copybot.find_commits_to_copy(
        copybot_config,
        copybot_config.upstream,
        copybot_config.downstreams[0],
        abandoned_changes=abandoned,
        include_change_id=True,
    )
    assert not commits_to_copy


def test_find_commits_to_copy_skips_external_pending(copybot_config) -> None:
    """Test find_commits_to_copy skips commits already open externally."""
    upstream_rev = "1111111111111111111111111111111111111111"
    copybot_config.upstream.repo.log_hashes = mock.Mock(
        return_value=[upstream_rev]
    )
    copybot_config.downstreams[0].repo.log_hashes = mock.Mock(return_value=[])
    external_pending = {
        upstream_rev: gerrit.GerritClInfo(
            change_id="Iexternal", hashtags="external-topic", ref="REF"
        )
    }
    commits_to_copy, *_ = copybot.find_commits_to_copy(
        copybot_config,
        copybot_config.upstream,
        copybot_config.downstreams[0],
        external_pending_changes=external_pending,
    )
    assert not commits_to_copy


def test_find_commits_to_copy_skips_external_pending_by_change_id(
    copybot_config,
) -> None:
    """Test find_commits_to_copy skips external pending matched by Change-Id."""
    upstream_rev = "1111111111111111111111111111111111111111"
    copybot_config.upstream.repo.log_hashes = mock.Mock(
        return_value=[upstream_rev]
    )
    copybot_config.downstreams[0].repo.log_hashes = mock.Mock(return_value=[])
    external_pending = {
        "some_other_rev": gerrit.GerritClInfo(
            change_id=CHANGE_ID, hashtags="external-topic", ref="REF"
        )
    }
    commits_to_copy, *_ = copybot.find_commits_to_copy(
        copybot_config,
        copybot_config.upstream,
        copybot_config.downstreams[0],
        external_pending_changes=external_pending,
        include_change_id=True,
    )
    assert not commits_to_copy


def test_find_pending_changes_scopes_abandoned_and_skips_missing_revision() -> (
    None
):
    """Test find_pending_changes scopes abandoned CLs and guards revision."""
    gerrit_inst = gerrit.Gerrit("chromium-review.googlesource.com")
    rev_hash = "1111111111111111111111111111111111111111"
    search_results = [
        {"change_id": "Imissing_current_rev", "status": "NEW"},
        {
            "change_id": "Imissing_revisions_dict",
            "status": "NEW",
            "current_revision": "deadbeef",
        },
        {
            "change_id": CHANGE_ID,
            "status": "NEW",
            "hashtags": ["ec-milestone-dispatch"],
            "current_revision": "rev1",
            "revisions": {
                "rev1": {
                    "ref": "refs/changes/01/1/1",
                    "commit": {
                        "message": f"Fix\n\nGitOrigin-RevId: {rev_hash}\n"
                    },
                }
            },
        },
    ]
    with mock.patch.object(
        gerrit_inst, "search", return_value=search_results
    ) as mock_search:
        pending, abandoned = gerrit_inst.find_pending_changes(
            project="chromiumos/platform/ec",
            branch="main",
            hashtags=["ec-milestone-dispatch"],
        )
    mock_search.assert_called_once_with(
        "(status:open or (status:abandoned hashtag:ec-milestone-dispatch)) "
        "project:chromiumos/platform/ec branch:main"
    )
    assert rev_hash in pending
    assert pending[rev_hash].change_id == CHANGE_ID
    assert not abandoned


def test_process_downstream_push_error_handled_gracefully(
    copybot_config,
) -> None:
    """Test that PushError during downstream push is caught and handled."""
    downstream = copybot_config.downstreams[0]
    downstream.head_sha = "head_sha"
    downstream.repo.rev_parse = mock.Mock(return_value="different_sha")
    downstream.repo.checkout = mock.Mock()
    with (
        mock.patch("copybot.fetch_downstream_target_head_from_remote"),
        mock.patch("copybot.fetch_history_length", return_value=1),
        mock.patch(
            "copybot.find_commits_to_copy",
            return_value=(["c1"], {}, {}, set(), False, set()),
        ),
        mock.patch("copybot.checkout_downstream_repo"),
        mock.patch(
            "copybot.cherry_pick_commits_to_downstream",
            return_value=([], [], [], ["c1"]),
        ),
        mock.patch(
            "copybot.push_changes_to_downstream",
            side_effect=gerrit.PushError("push rejected"),
        ),
    ):
        # pylint: disable=protected-access
        applied, pending = copybot._process_downstream(
            0,
            downstream,
            gerrit.Gerrit,
            copybot_config,
            patch_dir="/tmp",
            skip_history_verify=True,
        )
        assert not applied
        assert not pending
        downstream.repo.checkout.assert_called_with("head_sha")


def test_git_repo_ls_remote_and_merge_base(tmp_path):
    """Test GitRepo.ls_remote_branches and merge_base on a real git repo."""
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    repo = gerrit.GitRepo(repo_dir)
    _, base_sha = create_commit(repo_dir, repo, "base")
    repo.checkout("main", "-B")
    _, main_sha = create_commit(repo_dir, repo, "main_file")
    repo.checkout(base_sha)
    repo.checkout("firmware-R150-16700.2.B", "-b")
    _, branch_sha = create_commit(repo_dir, repo, "branch_file")

    branches = repo.ls_remote_branches(str(repo_dir))
    assert branches["main"] == main_sha
    assert branches["firmware-R150-16700.2.B"] == branch_sha
    assert repo.merge_base(main_sha, branch_sha) == base_sha


def test_pseudoheaders_get_all() -> None:
    """Test Pseudoheaders.get_all returns all matching header values."""
    msg = (
        "Subject\n\n"
        "BRANCH=firmware-skyrim-15390.B\n"
        "BRANCH=firmware-corsola-15194.B\n"
        "Change-Id: I1234567890abcdef1234567890abcdef12345678\n"
    )
    pseudoheaders, _ = gerrit.Pseudoheaders.from_commit_message(msg)
    assert pseudoheaders.get_all("BRANCH") == [
        "firmware-skyrim-15390.B",
        "firmware-corsola-15194.B",
    ]
    assert not pseudoheaders.get_all("NonExistent")


def test_cherry_pick_allow_conflict_empty_commit(tmp_path) -> None:
    """Test GitRepo.cherry_pick(allow_conflict=True) on an empty commit."""
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    repo = gerrit.GitRepo(repo_dir)
    _, base_sha = create_commit(repo_dir, repo, "base")
    repo.checkout("main", "-B")
    _, main_sha = create_commit(repo_dir, repo, "shared.txt")
    repo.checkout(base_sha)
    repo.checkout("branch", "-b")
    create_commit(repo_dir, repo, "shared.txt")

    with pytest.raises(gerrit.EmptyCommitError):
        repo.cherry_pick(main_sha, allow_conflict=True)


def test_parse_and_resolve_branch_tags() -> None:
    """Test parsing BRANCH= tags and resolving exact and prefix matches."""
    msg = (
        "mb/google/skyrim: Enable feature\n\n"
        "BUG=b:12345\n"
        "BRANCH=none, firmware-skyrim-15390.B, firmware-corsola\n"
        "Original-BRANCH=main, firmware-brya\n"
        "Branches: N/A, all\n"
    )
    tags = copybot.parse_commit_branch_tags(msg)
    assert tags == [
        "firmware-skyrim-15390.B",
        "firmware-corsola",
        "firmware-brya",
    ]
    remote_branches = [
        "main",
        "firmware-skyrim-15390.B",
        "firmware-corsola-15194.B",
        "firmware-brya-14505.B",
        "firmware-brya-14505.622.B",
    ]
    resolved = copybot.get_commit_target_branches(msg, remote_branches)
    assert resolved == {
        "firmware-skyrim-15390.B",
        "firmware-corsola-15194.B",
        "firmware-brya-14505.B",
    }
    assert not copybot.resolve_branch_tag("nonexistent", remote_branches)


def test_discover_milestone_branches() -> None:
    """Test discovering and sorting milestone branches by milestone number."""
    remote_branches = {
        "main": "111",
        "firmware-R152-16430.B": "222",
        "firmware-R149-16300.B": "333",
        "firmware-R150-16371.B": "444",
        "firmware-R151-16400.B": "555",
        "firmware-skyrim-15390.B": "666",
    }
    discovered = copybot.discover_milestone_branches(
        remote_branches,
        r"^firmware-R(\d+)-.*",
        min_milestone=150,
    )
    assert discovered == [
        (150, "firmware-R150-16371.B"),
        (151, "firmware-R151-16400.B"),
        (152, "firmware-R152-16430.B"),
    ]


def test_branch_tag_dispatch_e2e(tmp_path, copybot_config):
    """Test end-to-end BRANCH= tag dispatch across firmware branches."""
    upstream_path = tmp_path / "upstream"
    downstream_path = tmp_path / "downstream"
    upstream_path.mkdir()
    downstream_path.mkdir()

    upstream_repo = gerrit.GitRepo(upstream_path)
    downstream_repo = gerrit.GitRepo(downstream_path)

    _, base_sha = create_commit(upstream_path, upstream_repo, "base_file")
    upstream_repo.checkout("main", "-B")

    # Setup downstream branches off base_sha
    downstream_repo.add_remote(name=REMOTE_NAME, url=str(upstream_path))
    downstream_repo.fetch(REMOTE_NAME)
    downstream_repo.checkout(base_sha)
    downstream_repo.checkout("main", "-b")
    downstream_repo.checkout(base_sha)
    downstream_repo.checkout("firmware-skyrim-15390.B", "-b")
    downstream_repo.checkout(base_sha)
    downstream_repo.checkout("firmware-corsola-15194.B", "-b")
    downstream_repo.checkout("main")

    # Create commits on upstream/main
    _, _ = create_commit(
        upstream_path,
        upstream_repo,
        "untagged_file",
        "mb/google: Untagged change\n\nBRANCH=none\n"
        "Change-Id: I1111111111111111111111111111111111111111\n",
    )
    _, skyrim_sha = create_commit(
        upstream_path,
        upstream_repo,
        "skyrim_file",
        "mb/google/skyrim: Fix frostflow\n\n"
        "BRANCH=firmware-skyrim-15390.B\n"
        "Change-Id: I2222222222222222222222222222222222222222\n",
    )
    _, corsola_sha = create_commit(
        upstream_path,
        upstream_repo,
        "corsola_file",
        "mb/google/corsola: Fix charging\n\n"
        "BRANCH=firmware-corsola\n"
        "Change-Id: I3333333333333333333333333333333333333333\n",
    )

    copybot_config.dry_run = True
    copybot_config.dispatch_branch_tags = True
    copybot_config.upstream.repo = upstream_repo
    copybot_config.upstream.url = str(upstream_path)
    copybot_config.upstream.branch = "main"
    copybot_config.upstream.history_starts_with = base_sha

    ds = copybot_config.downstreams[0]
    ds.repo = downstream_repo
    ds.url = str(downstream_path)
    ds.history_starts_with = ""
    ds.history_limit = 0
    ds.is_local = True

    with tempfile.TemporaryDirectory("_patches_branch_tag") as patch_dir:
        copybot.run_copybot(GerritMock, copybot_config, patch_dir)

    skyrim_hashes = downstream_repo.log_hashes("firmware-skyrim-15390.B")
    assert len(skyrim_hashes) == 2
    skyrim_msg = downstream_repo.get_commit_message(skyrim_hashes[0])
    assert gerrit.get_origin_rev_id(skyrim_msg) == skyrim_sha

    corsola_hashes = downstream_repo.log_hashes("firmware-corsola-15194.B")
    assert len(corsola_hashes) == 2
    corsola_msg = downstream_repo.get_commit_message(corsola_hashes[0])
    assert gerrit.get_origin_rev_id(corsola_msg) == corsola_sha

    # Verify idempotence on a second run
    copybot_config.downstreams = [ds]
    with tempfile.TemporaryDirectory("_patches_branch_tag_2") as patch_dir:
        copybot.run_copybot(GerritMock, copybot_config, patch_dir)

    assert len(downstream_repo.log_hashes("firmware-skyrim-15390.B")) == 2
    assert len(downstream_repo.log_hashes("firmware-corsola-15194.B")) == 2


def test_milestone_waterfall_dispatch_e2e(tmp_path, copybot_config):
    """Test milestone waterfall propagation from older branches to newer."""
    repo_path = tmp_path / "firmware_repo"
    repo_path.mkdir()
    repo = gerrit.GitRepo(repo_path)

    _, _ = create_commit(repo_path, repo, "initial")
    repo.checkout("main", "-B")

    # Cut R149 (below min_milestone=150; should be ignored)
    repo.checkout("firmware-R149-16300.B", "-b")
    _, r149_only_sha = create_commit(
        repo_path,
        repo,
        "r149_fix",
        "R149 only fix\n\n"
        "Change-Id: I0149014901490149014901490149014901490149\n",
    )

    # Advance main and cut R150
    repo.checkout("main")
    _, r150_bp = create_commit(
        repo_path,
        repo,
        "main_before_r150",
        "Main before R150\n\n"
        "Change-Id: I0150000000000000000000000000000000000000\n",
    )
    repo.checkout("firmware-R150-16371.B", "-b")

    # Advance main before cutting R151 (this commit is on main, R151, R152
    # via branch history, and must NOT be duplicated when R150 waterfalls)
    repo.checkout("main")
    _, _ = create_commit(
        repo_path,
        repo,
        "main_before_r151",
        "Main before R151\n\n"
        "Change-Id: I0151000000000000000000000000000000000000\n",
    )
    repo.checkout("firmware-R151-16400.B", "-b")

    # Advance main before cutting R152
    repo.checkout("main")
    _, _ = create_commit(
        repo_path,
        repo,
        "main_before_r152",
        "Main before R152\n\n"
        "Change-Id: I0152000000000000000000000000000000000000\n",
    )
    repo.checkout("firmware-R152-16430.B", "-b")

    # Land a commit on main after R152 (Change-Id: I_already_on_main), then
    # modify the same file again on main so cherry-picking it to main without
    # Change-Id deduplication would fail with a merge conflict instead of
    # being silently ignored as an empty commit.
    repo.checkout("main")
    cid_already_on_main = "Iaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    _, main_post_r152_sha = create_commit(
        repo_path,
        repo,
        "panther_lake_fix",
        "soc/intel/ptl: Fix S0ix\n\n" f"Change-Id: {cid_already_on_main}\n",
    )
    (repo_path / "panther_lake_fix").write_text("panther_lake_fix_v2_on_main")
    repo.add(["panther_lake_fix"])
    repo.commit(
        "soc/intel/ptl: Follow-up on main\n\n"
        "Change-Id: Idddddddddddddddddddddddddddddddddddddddd\n"
    )

    # Scenario 1 (b/570505987): Human cherry-picks panther_lake_fix to R150,
    # forgetting R151 and R152. Also human lands a direct fix on R150 only.
    repo.checkout("firmware-R150-16371.B")
    cid_r150_only = "Ibbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    _, _ = create_commit(
        repo_path,
        repo,
        "panther_lake_fix",
        "soc/intel/ptl: Fix S0ix\n\n"
        f"Change-Id: {cid_already_on_main}\n"
        f"(cherry picked from commit {main_post_r152_sha})\n",
    )
    _, _ = create_commit(
        repo_path,
        repo,
        "r150_direct_fix",
        "ec/google: R150 direct fix\n\n" f"Change-Id: {cid_r150_only}\n",
    )

    # Scenario 2: Human lands a fix on R151 only, forgetting R152 and main.
    repo.checkout("firmware-R151-16400.B")
    cid_r151_only = "Icccccccccccccccccccccccccccccccccccccccc"
    _, _ = create_commit(
        repo_path,
        repo,
        "r151_direct_fix",
        "ec/google: R151 direct fix\n\n" f"Change-Id: {cid_r151_only}\n",
    )
    repo.checkout("main")

    copybot_config.dry_run = True
    copybot_config.dynamic_downstream_pattern = r"^firmware-R(\d+)-.*"
    copybot_config.min_milestone = 150
    copybot_config.include_main_branch = True
    copybot_config.upstream.repo = repo
    copybot_config.upstream.url = str(repo_path)
    copybot_config.upstream.branch = "main"

    ds = copybot_config.downstreams[0]
    ds.repo = repo
    ds.url = str(repo_path)
    ds.is_local = True
    ds.keep_pseudoheaders = ["Change-Id"]

    with tempfile.TemporaryDirectory("_patches_waterfall") as patch_dir:
        copybot.run_copybot(GerritMock, copybot_config, patch_dir)

    def _branch_change_ids(branch_name: str) -> list[str]:
        hashes = repo.log_hashes(f"{ r150_bp }..{branch_name}")
        return [
            gerrit.get_change_id(repo.get_commit_message(h))
            for h in hashes
            if gerrit.get_change_id(repo.get_commit_message(h))
        ]

    # R149 must not be touched or propagated
    assert repo.log_hashes("firmware-R149-16300.B")[0] == r149_only_sha
    assert cid_already_on_main in _branch_change_ids("firmware-R151-16400.B")
    assert cid_r150_only in _branch_change_ids("firmware-R151-16400.B")

    r152_cids = _branch_change_ids("firmware-R152-16430.B")
    assert r152_cids.count(cid_already_on_main) == 1
    assert r152_cids.count(cid_r150_only) == 1
    assert r152_cids.count(cid_r151_only) == 1

    main_cids = _branch_change_ids("main")
    assert main_cids.count(cid_already_on_main) == 1
    assert main_cids.count(cid_r150_only) == 1
    assert main_cids.count(cid_r151_only) == 1

    # Verify idempotence on second run
    r151_len = len(repo.log_hashes("firmware-R151-16400.B"))
    r152_len = len(repo.log_hashes("firmware-R152-16430.B"))
    main_len = len(repo.log_hashes("main"))
    with tempfile.TemporaryDirectory("_patches_waterfall_2") as patch_dir:
        copybot.run_copybot(GerritMock, copybot_config, patch_dir)
    assert len(repo.log_hashes("firmware-R151-16400.B")) == r151_len
    assert len(repo.log_hashes("firmware-R152-16430.B")) == r152_len
    assert len(repo.log_hashes("main")) == main_len


def test_milestone_waterfall_allow_conflict_defers_error(
    tmp_path, copybot_config
):
    """Test ALLOW_CONFLICT in milestone waterfall processes all branches."""
    repo_path = tmp_path / "conflict_repo"
    repo_path.mkdir()
    repo = gerrit.GitRepo(repo_path)

    _, _ = create_commit(repo_path, repo, "target.txt", "Add target\n")
    repo.checkout("main", "-B")
    repo.checkout("firmware-R150-16371.B", "-b")
    repo.checkout("main")
    repo.checkout("firmware-R151-16400.B", "-b")

    # Delete target.txt on R151 so modifying it on R150 triggers modify/delete
    (repo_path / "target.txt").unlink()
    repo.add(["target.txt"], stage=True)
    repo.commit(
        "Remove target on R151\n\n"
        "Change-Id: I1511511511511511511511511511511511511511\n"
    )

    # Modify target.txt on R150
    repo.checkout("firmware-R150-16371.B")
    cid_conflict = "I1501501501501501501501501501501501501501"
    (repo_path / "target.txt").write_text("modified_on_r150\n")
    repo.add(["target.txt"])
    r150_conflict_sha = repo.commit(
        f"Modify target on R150\n\nChange-Id: {cid_conflict}\n"
    )
    repo.checkout("main")

    copybot_config.dry_run = True
    copybot_config.merge_conflict_behavior = (
        gerrit.MergeConflictBehavior.ALLOW_CONFLICT
    )
    copybot_config.dynamic_downstream_pattern = r"^firmware-R(\d+)-.*"
    copybot_config.min_milestone = 150
    copybot_config.include_main_branch = True
    copybot_config.upstream.repo = repo
    copybot_config.upstream.url = str(repo_path)
    copybot_config.upstream.branch = "main"

    ds = copybot_config.downstreams[0]
    ds.repo = repo
    ds.url = str(repo_path)
    ds.is_local = True
    ds.keep_pseudoheaders = ["Change-Id"]

    with tempfile.TemporaryDirectory("_patches_conflict") as patch_dir:
        with pytest.raises(gerrit.MergeConflictsError) as exc_info:
            copybot.run_copybot(GerritMock, copybot_config, patch_dir)
    assert exc_info.value.commits == [r150_conflict_sha]

    # Conflicted commit on R151 has Commit: false, AND main still received it
    r151_top_msg = repo.get_commit_message(
        repo.log_hashes("firmware-R151-16400.B")[0]
    )
    assert "Commit: false" in r151_top_msg
    assert gerrit.get_change_id(r151_top_msg) == cid_conflict

    main_top_msg = repo.get_commit_message(repo.log_hashes("main")[0])
    assert gerrit.get_change_id(main_top_msg) == cid_conflict
    assert "Commit: false" not in main_top_msg


@mock.patch("gerrit.GitRepo", GitRepoMock)
def test_parse_firmware_dispatch_configs(tmp_path) -> None:
    """Test parsing the coreboot and EC firmware dispatch config files."""
    branch_cfg = copybot_argparser.parse_copybot_config(
        tmp_path, ["--config", "config/coreboot/branch-dispatch.ini"]
    )
    assert branch_cfg.dispatch_branch_tags is True
    assert not branch_cfg.dynamic_downstream_pattern
    assert "BRANCH" in branch_cfg.downstreams[0].keep_pseudoheaders
    assert "Change-Id" in branch_cfg.downstreams[0].keep_pseudoheaders
    assert (
        branch_cfg.merge_conflict_behavior
        is gerrit.MergeConflictBehavior.ALLOW_CONFLICT
    )

    milestone_cfg = copybot_argparser.parse_copybot_config(
        tmp_path, ["--config", "config/coreboot/milestone-dispatch.ini"]
    )
    assert (
        milestone_cfg.dynamic_downstream_pattern
        == r"^firmware-R(\d+)-[\d.]+\.B$"
    )
    assert milestone_cfg.min_milestone == 150
    assert milestone_cfg.include_main_branch is True
    assert "Change-Id" in milestone_cfg.downstreams[0].keep_pseudoheaders
    assert (
        milestone_cfg.merge_conflict_behavior
        is gerrit.MergeConflictBehavior.ALLOW_CONFLICT
    )

    coreboot_main_cfg = copybot_argparser.parse_copybot_config(
        tmp_path, ["--config", "config/coreboot/main.ini"]
    )
    assert (
        "Change-Id" not in coreboot_main_cfg.downstreams[0].keep_pseudoheaders
    )
    assert "BRANCH" in coreboot_main_cfg.downstreams[0].keep_pseudoheaders

    ec_milestone_cfg = copybot_argparser.parse_copybot_config(
        tmp_path, ["--config", "config/ec/milestone-dispatch.ini"]
    )
    assert (
        ec_milestone_cfg.dynamic_downstream_pattern
        == r"^firmware-R(\d+)-[\d.]+\.B-main$"
    )
    assert ec_milestone_cfg.min_milestone == 149
    assert "Change-Id" in ec_milestone_cfg.downstreams[0].keep_pseudoheaders

    ec_legacy_milestone_cfg = copybot_argparser.parse_copybot_config(
        tmp_path, ["--config", "config/ec/milestone-dispatch-legacy.ini"]
    )
    assert (
        ec_legacy_milestone_cfg.dynamic_downstream_pattern
        == r"^firmware-R(\d+)-[\d.]+\.B-ec-legacy$"
    )
    assert ec_legacy_milestone_cfg.upstream.branch == "ec-legacy"
    assert (
        "Change-Id" in ec_legacy_milestone_cfg.downstreams[0].keep_pseudoheaders
    )

    ec_legacy_branch_cfg = copybot_argparser.parse_copybot_config(
        tmp_path, ["--config", "config/ec/branch-dispatch-legacy.ini"]
    )
    assert ec_legacy_branch_cfg.dispatch_branch_tags is True
    assert ec_legacy_branch_cfg.upstream.branch == "ec-legacy"

    ec_jobs = copybot.create_luci_config(
        pathlib.Path(__file__).parent / "config" / "ec"
    )
    assert len(ec_jobs) == 1
    assert ec_jobs[0].config_file == [
        "branch-dispatch-legacy.ini",
        "branch-dispatch.ini",
        "milestone-dispatch-legacy.ini",
        "milestone-dispatch.ini",
    ]


def test_run_git_suppresses_processing_changes_stderr(
    tmp_path: pathlib.Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Test _run_git suppresses remote: Processing changes lines on error."""
    # pylint: disable=protected-access
    repo = gerrit.GitRepo(tmp_path)
    stderr_output = (
        "remote: \n"
        "remote: Processing changes: (\\)        \r"
        "remote: Processing changes: (|)        \r"
        "remote: Processing changes: updated: 144 (/)        \r"
        '[W git.go:288] Transient error string identified in STDERR: "'
        'remote: \\rremote: Processing changes: (\\\\)"\n'
        "remote: Processing changes: refs: 1, done            \n"
        " ! [remote rejected] HEAD -> refs/for/main (no new changes)\n"
    )
    err = gerrit.subprocess.CalledProcessError(
        returncode=1,
        cmd=["git", "push"],
        output="",
        stderr=stderr_output,
    )
    with mock.patch("subprocess.run", side_effect=err):
        with caplog.at_level(logging.ERROR):
            with pytest.raises(gerrit.subprocess.CalledProcessError):
                repo._run_git("push")

    logged_text = "\n".join(r.getMessage() for r in caplog.records)
    assert "Processing changes" not in logged_text
    assert "Transient error string identified in STDERR:" not in logged_text
    assert "! [remote rejected] HEAD -> refs/for/main" in logged_text


def test_cherry_pick_conflict_does_not_overwrite_downstream(
    tmp_path: pathlib.Path,
) -> None:
    """Verifies conflicting cherry-picks raise instead of taking theirs."""
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    repo = gerrit.GitRepo(repo_dir)
    kconfig = repo_dir / "Kconfig"

    kconfig.write_text('endchoice\n\nchoice\n\tprompt "Section"\n')
    repo.add(["Kconfig"])
    base_sha = repo.commit("base")

    repo.checkout("r156", "-b")
    kconfig.write_text(
        "endchoice\n\n"
        "choice PICOLIBC_IO_LEVEL\n\tdefault PICOLIBC_IO_INTEGER\nendchoice\n"
        'choice\n\tprompt "Section"\n'
    )
    repo.add(["Kconfig"])
    r156_sha = repo.commit("r156 pick")

    repo.checkout(base_sha)
    repo.checkout("r158", "-b")
    r158_content = (
        "endchoice\n\n"
        "choice STD_C\n\tdefault STD_C23\nendchoice\n\n"
        'choice\n\tprompt "Section"\n'
    )
    kconfig.write_text(r158_content)
    repo.add(["Kconfig"])
    repo.commit("r158 std_c23")

    with pytest.raises(gerrit.MergeConflictError):
        repo.cherry_pick(r156_sha)
    assert kconfig.read_text() == r158_content

    repo.cherry_pick(r156_sha, allow_conflict=True)
    merged = kconfig.read_text()
    assert "<<<<<<<" in merged
    assert "choice STD_C" in merged
    assert "choice PICOLIBC_IO_LEVEL" in merged


def test_cherry_pick_subtree_conflict_does_not_overwrite_downstream(
    tmp_path: pathlib.Path,
) -> None:
    """Verifies subtree 3-way conflicts reset cleanly or keep markers."""
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    patch_dir = tmp_path / "patches"
    patch_dir.mkdir()
    repo = gerrit.GitRepo(repo_dir)
    sub_file = repo_dir / "sub" / "Kconfig"
    sub_file.parent.mkdir()

    sub_file.write_text("line1\nbase\n")
    repo.add(["sub/Kconfig"])
    base_sha = repo.commit("base")

    repo.checkout("up", "-b")
    sub_file.write_text("line1\nupstream_change\n")
    (repo_dir / "sub" / "added.txt").write_text("added\n")
    repo.add(["sub"], stage=True)
    up_sha = repo.commit("upstream")

    repo.checkout(base_sha)
    repo.checkout("down", "-b")
    sub_file.write_text("line1\ndownstream_change\n")
    repo.add(["sub/Kconfig"])
    repo.commit("downstream")

    with pytest.raises(gerrit.MergeConflictError):
        repo.cherry_pick(
            up_sha,
            patch_dir=patch_dir,
            upstream_subtree="sub",
            downstream_subtree="sub",
        )
    assert sub_file.read_text() == "line1\ndownstream_change\n"
    assert not (repo_dir / "sub" / "added.txt").exists()

    repo.cherry_pick(
        up_sha,
        patch_dir=patch_dir,
        upstream_subtree="sub",
        downstream_subtree="sub",
        allow_conflict=True,
    )
    merged = sub_file.read_text()
    assert "<<<<<<<" in merged
    assert "downstream_change" in merged
    assert "upstream_change" in merged


def test_git_repo_init_uses_main_branch(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifies GitRepo initializes branch main despite init.defaultBranch."""
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "init.defaultBranch")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "other-default")
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    repo = gerrit.GitRepo(repo_dir)
    _, sha = create_commit(repo_dir, repo, "initial")
    assert repo.ls_remote_branches(str(repo_dir)) == {"main": sha}


def test_pytest_wrapper_propagates_nonzero_exit_code(
    tmp_path: pathlib.Path,
) -> None:
    """Verifies pytest_wrapper exits non-zero when a pytest test fails."""
    failing_test = tmp_path / "test_failing.py"
    failing_test.write_text("def test_fail():\n    assert False\n")
    wrapper = pathlib.Path(__file__).resolve().parent / "pytest_wrapper"
    result = subprocess.run(
        [str(wrapper), "-q", str(failing_test)],
        cwd=tmp_path,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
    )
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
