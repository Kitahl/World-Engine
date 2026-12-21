from world_engine.turn_policy import image_directive, turn_directives


def test_every_playable_directive_requires_story_and_markdown_options():
    directives = turn_directives(task="dialogue", choice_options=["Ask about the road", "Leave"])

    presentation = directives["player_presentation"]
    assert presentation["final_response_required"] is True
    assert presentation["order"] == [
        "story",
        "available_locations_and_actions",
        "optional_image",
    ]
    assert presentation["options_heading"] == "Available locations and actions"
    assert "Markdown bullet list" in presentation["options_format"]
    assert "Every playable scene" in presentation["applies_to"]


def test_ordinary_option_menu_does_not_automatically_become_event_choice():
    directives = turn_directives(
        task="routine",
        choice_options=["Look around", "Speak to the guard", "Take the road"],
    )

    policy = directives["decision_image_policy"]
    assert policy["automatic"] is False
    assert "save resume" in policy["instruction"]
    assert "mere presence of two or more options" in policy["instruction"]


def test_required_image_never_replaces_final_player_text():
    directive = image_directive(
        {
            "should_generate": True,
            "prompt": "A gate at dawn",
            "title": "North Gate — Arrival",
        }
    )

    assert directive["final_text_required"] is True
    assert directive["order"] == "after_player_text"
    assert directive["text_before_generation_required"] is True
    assert "not merely an internal draft" in directive["instruction"]
    assert "publish and accept" in directive["instruction"]
    assert "never defer playable text" in directive["instruction"]
    assert "may never be the whole response" in directive["instruction"]
