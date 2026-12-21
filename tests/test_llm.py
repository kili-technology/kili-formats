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


def _job_at(level):
    return {"JOB": {"mlTask": "CLASSIFICATION", "level": level, "content": {"input": "radio"}}}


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

    jobs = {**_job_at("foo"), "OTHER": {"mlTask": "CLASSIFICATION", "level": "round"}}
    other = {**_answer_at("round"), "id": "other", "job": "OTHER"}

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        [_answer_at("round"), other], STALE_CHAT_ITEMS, jobs
    )

    assert formatted_label == {
        "completion": {},
        "conversation": {},
        "round": {"OTHER": {0: {"categories": ["YES"]}}},
    }
