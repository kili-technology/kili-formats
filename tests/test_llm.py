import os
import tempfile

import pytest

from kili_formats.format.llm import (
    convert_from_kili_to_llm_rlhf_format,
    convert_from_kili_to_llm_static_or_dynamic_format,
)

from .fakes.llm_dynamic import (
    jobs,
    llm_dynamic_annotations,
    llm_dynamic_chat_items,
    llm_dynamic_expected_label,
)
from .fakes.llm_rlhf import (
    llm_rlhf_assets,
    llm_rlhf_expected_result,
    llm_rlhf_json_interface,
    mock_raw_asset_content,
)
from .fakes.llm_static import (
    llm_static_annotations,
    llm_static_chat_items,
    llm_static_expected_result,
    llm_static_sub_job_annotations,
    llm_static_sub_job_chat_items,
    llm_static_sub_job_expected_result,
    llm_static_sub_job_jobs,
)


def test_convert_from_kili_to_llm_dynamic_format():
    """Test the conversion from Kili format to LLM dynamic format."""

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        llm_dynamic_annotations, llm_dynamic_chat_items, jobs
    )

    assert formatted_label == llm_dynamic_expected_label


def test_convert_from_kili_to_llm_static_format():
    """Test the conversion from Kili format to LLM static format."""

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        llm_static_annotations, llm_static_chat_items, jobs
    )

    assert formatted_label == llm_static_expected_result


def test_convert_from_kili_to_llm_static_format_nests_sub_jobs_under_their_parent():
    """A sub-job's answers sit under its parent's answer, at any depth, never as a job of their own."""

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        llm_static_sub_job_annotations, llm_static_sub_job_chat_items, llm_static_sub_job_jobs
    )

    assert formatted_label == llm_static_sub_job_expected_result


def test_convert_from_kili_to_llm_rlhf_format():
    """Test the conversion from Kili format to LLM static format."""

    fd, path = tempfile.mkstemp()
    try:
        with os.fdopen(fd, "w") as tmp:
            tmp.write(mock_raw_asset_content)
        for mocked_asset in llm_rlhf_assets:
            mocked_asset["content"] = path
        print("mocked_asset", mocked_asset["content"])
        formatted_label = convert_from_kili_to_llm_rlhf_format(
            llm_rlhf_assets, llm_rlhf_json_interface, logging=None
        )
        assert formatted_label == llm_rlhf_expected_result
    finally:
        os.remove(path)


STALE_CHAT_ITEMS = [
    {"id": "prompt", "role": "USER", "content": "Capital of France?"},
    {"id": "reply-a", "role": "ASSISTANT", "content": "Paris.", "parentId": "prompt"},
    {"id": "reply-b", "role": "ASSISTANT", "content": "Lyon.", "parentId": "prompt"},
]
CHAT_ITEM_AT_LEVEL = {"round": "prompt", "completion": "reply-a", "conversation": None}


def _answer_at(level):
    return {
        "id": f"answer-{level}",
        "job": "JOB",
        "path": [],
        "chatItemId": CHAT_ITEM_AT_LEVEL[level],
        "annotationValue": {"categories": ["YES"]},
    }


YES = {"categories": {"YES": {"children": [], "name": "Yes"}}, "input": "radio"}


def _job_at(level):
    return {"JOB": {"mlTask": "CLASSIFICATION", "level": level, "content": YES}}


@pytest.mark.parametrize(
    ("answered_at", "moved_to"),
    [(a, b) for a in CHAT_ITEM_AT_LEVEL for b in CHAT_ITEM_AT_LEVEL if a != b],
)
def test_convert_from_kili_to_llm_static_format_leaves_out_an_answer_its_job_moved_away_from(
    answered_at, moved_to
):
    """An answer given before its job moved to another level is not the job's answer there."""

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        [_answer_at(answered_at)], STALE_CHAT_ITEMS, _job_at(moved_to)
    )

    assert formatted_label == {"completion": {}, "conversation": {}, "round": {}}


def test_convert_from_kili_to_llm_static_format_keeps_the_answer_at_the_job_new_level():
    """Once answered at its new level too, only that answer is exported."""

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        [_answer_at("round"), _answer_at("conversation")], STALE_CHAT_ITEMS, _job_at("conversation")
    )

    assert formatted_label["conversation"] == {"JOB": {"categories": ["YES"]}}


def test_convert_from_kili_to_llm_static_format_skips_a_job_at_an_unknown_level():
    """A level the labeling interface does not know shows the job nowhere: the rest still exports."""

    jobs = {
        **_job_at("foo"),
        "OTHER": {"mlTask": "CLASSIFICATION", "level": "round", "content": YES},
    }
    other = {**_answer_at("round"), "id": "other", "job": "OTHER"}

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        [_answer_at("round"), other], STALE_CHAT_ITEMS, jobs
    )

    assert formatted_label == {
        "completion": {},
        "conversation": {},
        "round": {"OTHER": {0: {"categories": ["YES"]}}},
    }


def _sub_job_jobs(why_children=("WHY",), why_categories=("SHORT",)):
    """A response rating whose "No" opens a "Why?" sub-job."""
    return {
        "JOB": {
            "mlTask": "CLASSIFICATION",
            "level": "completion",
            "content": {
                "categories": {"NO": {"children": list(why_children), "name": "No"}},
                "input": "radio",
            },
        },
        "WHY": {
            "mlTask": "CLASSIFICATION",
            "isChild": True,
            "content": {
                "categories": {c: {"children": [], "name": c} for c in why_categories},
                "input": "radio",
            },
        },
    }


SUB_JOB_ANSWERS = [
    {
        "id": "rating",
        "job": "JOB",
        "path": [],
        "chatItemId": "reply-a",
        "annotationValue": {"categories": ["NO"]},
    },
    {
        "id": "why",
        "job": "WHY",
        "path": [["rating", "NO"]],
        "chatItemId": "reply-a",
        "annotationValue": {"categories": ["SHORT"]},
    },
]


@pytest.mark.parametrize(
    ("jobs", "expected"),
    [
        (_sub_job_jobs(), {"categories": ["NO"], "children": {"WHY": {"categories": ["SHORT"]}}}),
        # the sub-job removed from the category
        (_sub_job_jobs(why_children=()), {"categories": ["NO"]}),
        # the sub-job removed from the interface
        ({"JOB": _sub_job_jobs(why_children=())["JOB"]}, {"categories": ["NO"]}),
        # the sub-job's category picked removed
        (_sub_job_jobs(why_categories=("LONG",)), {"categories": ["NO"]}),
    ],
)
def test_convert_from_kili_to_llm_static_format_exports_the_sub_jobs_the_interface_still_opens(
    jobs, expected
):
    """A sub-job's answer is exported while its parent's category opens it, with a pick it still has."""

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        SUB_JOB_ANSWERS, STALE_CHAT_ITEMS, jobs
    )

    assert formatted_label["completion"] == {"JOB": {"reply-a": expected}}


def test_convert_from_kili_to_llm_static_format_leaves_out_a_pick_the_job_no_longer_has():
    """A category removed from the job is no longer its answer, as in the labeling interface."""

    jobs = {
        "JOB": {**_job_at("completion")["JOB"], "content": {"categories": {}, "input": "radio"}}
    }

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        [_answer_at("completion")], STALE_CHAT_ITEMS, jobs
    )

    assert formatted_label == {"completion": {}, "conversation": {}, "round": {}}
