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


def _sub_job_jobs():
    """A response rating whose "No" opens a "Why?" sub-job."""
    return {
        "JOB": {
            "mlTask": "CLASSIFICATION",
            "level": "completion",
            "content": {
                "categories": {"NO": {"children": ["WHY"], "name": "No"}},
                "input": "radio",
            },
        },
        "WHY": {
            "mlTask": "CLASSIFICATION",
            "isChild": True,
            "content": {
                "categories": {"SHORT": {"children": [], "name": "Short"}},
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


def test_convert_from_kili_to_llm_static_format_exports_a_round_sub_job_under_its_parent_only():
    """A sub-job answered on a prompt is no round job of its own, though it holds no level."""

    jobs = _sub_job_jobs()
    jobs["JOB"]["level"] = "round"
    on_prompt = [{**answer, "chatItemId": "prompt"} for answer in SUB_JOB_ANSWERS]

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        on_prompt, STALE_CHAT_ITEMS, jobs
    )

    assert formatted_label["round"] == {
        "JOB": {0: {"categories": ["NO"], "children": {"WHY": {"categories": ["SHORT"]}}}}
    }


def test_convert_from_kili_to_llm_static_format_leaves_out_a_sub_job_removed_from_the_interface():
    """A removed sub-job is no longer exported, as a removed root job is not."""

    jobs = _sub_job_jobs()
    del jobs["WHY"]

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        SUB_JOB_ANSWERS, STALE_CHAT_ITEMS, jobs
    )

    assert formatted_label["completion"] == {"JOB": {"reply-a": {"categories": ["NO"]}}}


def test_convert_from_kili_to_llm_static_format_keeps_picks_renamed_or_removed_since():
    """What a label recorded is exported whole: renaming an option or removing a category loses no answer."""

    jobs = _sub_job_jobs()
    jobs["JOB"]["content"]["categories"] = {"REJECTED": {"children": ["WHY"], "name": "Rejected"}}
    jobs["WHY"]["content"]["categories"] = {}
    jobs["COMPARISON_JOB"] = {
        "mlTask": "COMPARISON",
        "content": {"input": "radio", "options": {"O": {"children": [], "name": "Much better"}}},
    }
    choice = {"code": "Better", "firstId": "reply-a", "secondId": "reply-b"}
    comparison = {
        "id": "choice",
        "job": "COMPARISON_JOB",
        "path": [],
        "chatItemId": "prompt",
        "annotationValue": {"choice": choice},
    }

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        [*SUB_JOB_ANSWERS, comparison], STALE_CHAT_ITEMS, jobs
    )

    assert formatted_label == {
        "completion": {
            "JOB": {
                "reply-a": {"categories": ["NO"], "children": {"WHY": {"categories": ["SHORT"]}}}
            }
        },
        "conversation": {},
        "round": {"COMPARISON_JOB": {0: choice}},
    }


def test_convert_from_kili_to_llm_static_format_reads_a_null_level_as_none():
    """A job whose level is null exports as one written without a level: per round."""

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        [_answer_at("round")], STALE_CHAT_ITEMS, _job_at(None)
    )

    assert formatted_label["round"] == {"JOB": {0: {"categories": ["YES"]}}}


def test_convert_from_kili_to_llm_static_format_leaves_out_a_sub_job_its_parent_no_longer_picks():
    """A sub-job answered under a category its parent no longer picks is not shown, nor exported."""

    jobs = _sub_job_jobs()
    jobs["JOB"]["content"]["categories"]["YES"] = {"children": ["WHY"], "name": "Yes"}
    rating = {**SUB_JOB_ANSWERS[0], "annotationValue": {"categories": ["YES"]}}

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        [rating, SUB_JOB_ANSWERS[1]], STALE_CHAT_ITEMS, jobs
    )

    assert formatted_label["completion"] == {"JOB": {"reply-a": {"categories": ["YES"]}}}


def _picks(annotation_id, job, categories, path=()):
    return {
        "id": annotation_id,
        "job": job,
        "path": [list(entry) for entry in path],
        "chatItemId": "reply-a",
        "annotationValue": {"categories": categories},
    }


def _multiple_choice_jobs():
    """Issues, several of which can be picked: two open "Why?", one opens "Where?" too."""
    jobs = _sub_job_jobs()
    jobs["JOB"]["content"] = {
        "categories": {
            "FACT": {"children": ["WHY", "WHERE"], "name": "Fact"},
            "TONE": {"children": ["WHY"], "name": "Tone"},
            "LATE": {"children": [], "name": "Late"},
        },
        "input": "checkbox",
    }
    jobs["WHERE"] = jobs["WHY"]
    return jobs


def test_convert_from_kili_to_llm_static_format_exports_a_shared_sub_job_under_each_of_its_picks():
    """A sub-job two picked answers open is answered under each: no answer is lost."""

    answers = [
        _picks("issues", "JOB", ["FACT", "TONE", "LATE"]),
        _picks("why-fact", "WHY", ["SHORT"], [("issues", "FACT")]),
        _picks("where-fact", "WHERE", ["TOP"], [("issues", "FACT")]),
        _picks("why-tone", "WHY", ["RUDE"], [("issues", "TONE")]),
    ]

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        answers, STALE_CHAT_ITEMS, _multiple_choice_jobs()
    )

    assert formatted_label["completion"]["JOB"]["reply-a"] == {
        "categories": ["FACT", "TONE", "LATE"],
        "children": {"WHY": {"categories": ["RUDE"]}, "WHERE": {"categories": ["TOP"]}},
        "childrenByCategory": {
            "FACT": {"WHY": {"categories": ["SHORT"]}, "WHERE": {"categories": ["TOP"]}},
            "TONE": {"WHY": {"categories": ["RUDE"]}},
        },
    }


@pytest.mark.parametrize("opening", ["FACT", "TONE"])
def test_convert_from_kili_to_llm_static_format_says_which_pick_a_shared_sub_job_is_answered_under(
    opening,
):
    """Two picked answers open the sub-job, answered under one of them only."""

    answers = [
        _picks("issues", "JOB", ["FACT", "TONE"]),
        _picks("why", "WHY", ["SHORT"], [("issues", opening)]),
    ]

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        answers, STALE_CHAT_ITEMS, _multiple_choice_jobs()
    )

    assert formatted_label["completion"]["JOB"]["reply-a"] == {
        "categories": ["FACT", "TONE"],
        "children": {"WHY": {"categories": ["SHORT"]}},
        "childrenByCategory": {opening: {"WHY": {"categories": ["SHORT"]}}},
    }


@pytest.mark.parametrize("picked", [["FACT", "LATE"], ["TONE"]])
def test_convert_from_kili_to_llm_static_format_keeps_only_children_while_no_sub_job_is_shared(
    picked,
):
    """Sub-jobs that one picked answer opens export as they always did."""

    answers = [
        _picks("issues", "JOB", picked),
        _picks("where-fact", "WHERE", ["TOP"], [("issues", "FACT")]),
        _picks("why-tone", "WHY", ["RUDE"], [("issues", "TONE")]),
    ]

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        answers, STALE_CHAT_ITEMS, _multiple_choice_jobs()
    )

    children = (
        {"WHERE": {"categories": ["TOP"]}}
        if "FACT" in picked
        else {"WHY": {"categories": ["RUDE"]}}
    )
    assert formatted_label["completion"]["JOB"]["reply-a"] == {
        "categories": picked,
        "children": children,
    }


def test_convert_from_kili_to_llm_static_format_says_the_pick_of_a_sub_job_moved_to_another_since():
    """The answer it was given under no longer opens the sub-job, another picked one does."""

    jobs = _multiple_choice_jobs()
    jobs["JOB"]["content"]["categories"]["FACT"]["children"] = []
    answers = [
        _picks("issues", "JOB", ["FACT", "TONE"]),
        _picks("why", "WHY", ["SHORT"], [("issues", "FACT")]),
    ]

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        answers, STALE_CHAT_ITEMS, jobs
    )

    assert formatted_label["completion"]["JOB"]["reply-a"] == {
        "categories": ["FACT", "TONE"],
        "children": {"WHY": {"categories": ["SHORT"]}},
        "childrenByCategory": {"FACT": {"WHY": {"categories": ["SHORT"]}}},
    }


def test_convert_from_kili_to_llm_static_format_keeps_each_answer_of_a_sub_job_no_pick_opens_now():
    """Answered under two picked answers, neither of which opens it since: no answer is lost."""

    jobs = _multiple_choice_jobs()
    jobs["JOB"]["content"]["categories"] = {}
    answers = [
        _picks("issues", "JOB", ["FACT", "TONE"]),
        _picks("why-fact", "WHY", ["SHORT"], [("issues", "FACT")]),
        _picks("why-tone", "WHY", ["RUDE"], [("issues", "TONE")]),
    ]

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        answers, STALE_CHAT_ITEMS, jobs
    )

    assert formatted_label["completion"]["JOB"]["reply-a"]["childrenByCategory"] == {
        "FACT": {"WHY": {"categories": ["SHORT"]}},
        "TONE": {"WHY": {"categories": ["RUDE"]}},
    }


def test_convert_from_kili_to_llm_static_format_keeps_only_children_while_a_shared_sub_job_is_unanswered():
    """Two picked answers open "Why?", but only "Where?", which one of them opens, is answered."""

    answers = [
        _picks("issues", "JOB", ["FACT", "TONE"]),
        _picks("where", "WHERE", ["TOP"], [("issues", "FACT")]),
    ]

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        answers, STALE_CHAT_ITEMS, _multiple_choice_jobs()
    )

    assert formatted_label["completion"]["JOB"]["reply-a"] == {
        "categories": ["FACT", "TONE"],
        "children": {"WHERE": {"categories": ["TOP"]}},
    }


def test_convert_from_kili_to_llm_static_format_reads_a_null_content_as_none():
    """A transcription job can be saved with a null content: its answer exports all the same."""

    jobs = {"JOB": {"mlTask": "TRANSCRIPTION", "level": "conversation", "content": None}}
    answer = {**_answer_at("conversation"), "annotationValue": {"text": "hi"}}

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        [answer], STALE_CHAT_ITEMS, jobs
    )

    assert formatted_label["conversation"] == {"JOB": {"text": "hi"}}


@pytest.mark.parametrize("level", ["completion", "conversation", "round", None])
def test_convert_from_kili_to_llm_static_format_exports_a_comparison_per_round_whatever_its_level(
    level,
):
    """A comparison is answered on a round's prompt, whatever level it holds."""

    comparison = {
        "mlTask": "COMPARISON",
        "content": {"input": "radio", "options": {"BETTER": {"children": [], "name": "Is better"}}},
    }
    if level:
        comparison["level"] = level
    choice = {"code": "Is better", "firstId": "reply-a", "secondId": "reply-b"}
    answer = {
        "id": "choice",
        "job": "COMPARISON_JOB",
        "path": [],
        "chatItemId": "prompt",
        "annotationValue": {"choice": choice},
    }

    formatted_label = convert_from_kili_to_llm_static_or_dynamic_format(
        [answer], STALE_CHAT_ITEMS, {"COMPARISON_JOB": comparison}
    )

    assert formatted_label == {
        "completion": {},
        "conversation": {},
        "round": {"COMPARISON_JOB": {0: choice}},
    }
