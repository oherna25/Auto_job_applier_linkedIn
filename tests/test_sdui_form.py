'''
The SDUI Easy Apply dialog (late 2026) is read with the same answers and the same
"never guess" rules as the classic form. The DOM is faked with small objects that answer
find_element / find_elements; `fixtures/08_easy_apply_sdui_form.html` holds the real markup
the fakes mimic (tests/test_selectors_groundtruth.py checks that markup).

License: MIT  (https://opensource.org/license/mit)
'''

import sys
import types

import pytest
from selenium.common.exceptions import NoSuchElementException


@pytest.fixture(scope="module")
def bot():
    '''Import runAiBot with a stubbed browser session, so importing it never opens Chrome.'''
    fake_chrome = types.ModuleType("modules.open_chrome")
    fake_chrome.options = fake_chrome.driver = fake_chrome.actions = fake_chrome.wait = None
    sys.modules["modules.open_chrome"] = fake_chrome
    import runAiBot
    return runAiBot


class El:
    '''Stand-in for a WebElement. `children` maps a locator to an element or a list of them.'''

    def __init__(self, text="", children=None, **attrs):
        self.text, self.children, self.attrs = text, children or {}, attrs
        self.clicks = 0
        self.selected = False

    def get_attribute(self, name):
        return self.attrs.get(name)

    def is_selected(self):
        return self.selected

    def click(self):
        self.clicks += 1

    def clear(self):
        self.attrs["value"] = ""

    def find_element(self, by, locator):
        found = self.children.get(locator)
        if found is None:
            raise NoSuchElementException(locator)
        return found[0] if isinstance(found, list) else found

    def find_elements(self, by, locator):
        found = self.children.get(locator)
        return found if isinstance(found, list) else [found] if found else []


OPTION_TEXT = "./ancestor::*[.//p][1][count(.//input)=1]//p"
AUTH = "Are you legally authorized to work in the United States?"


def radio_field(question, options, selected=None):
    '''A radio group as SDUI renders it. Returns (container, {option text: (input, label)}).'''
    inputs, labels, by_text = [], {}, {}
    for i, text in enumerate(options):
        radio = El(children={OPTION_TEXT: El(text=text)}, id=f"r{i}", value="on", **{"aria-label": question})
        radio.selected = text == selected
        label = El()
        inputs.append(radio)
        labels[f'.//label[@for="r{i}"]'] = label
        by_text[text] = (radio, label)
    return El(children={".//input[@type='radio']": inputs, **labels}, componentkey="easyApplyFieldFocus_x"), by_text


def text_field(question, value=""):
    box = El(value=value, type="text", **{"aria-label": question})
    return El(children={".//input[@type='text']": box}, componentkey="easyApplyFieldFocus_x"), box


@pytest.fixture
def run(bot, monkeypatch):
    '''Runs answer_sdui_questions over fields; returns (questions_list, typed, JS clicks).'''
    typed, js_clicks = [], []
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)
    monkeypatch.setattr(bot, "human_type", lambda box, text: typed.append((box, text)))
    monkeypatch.setattr(bot, "driver", types.SimpleNamespace(execute_script=lambda js, el: js_clicks.append(el)), raising=False)
    keys = []
    fake_actions = types.SimpleNamespace(perform=lambda: None)
    fake_actions.send_keys = lambda k: keys.append(k) or fake_actions
    monkeypatch.setattr(bot, "actions", fake_actions, raising=False)
    monkeypatch.setattr(bot, "sleep", lambda s: None)
    monkeypatch.setattr(bot, "use_AI", False)
    monkeypatch.setattr(bot, "overwrite_previous_answers", False)
    monkeypatch.setattr(bot, "legally_authorized", "Yes")
    monkeypatch.setattr(bot, "current_city", "Testville")
    bot.randomly_answered_questions.clear()
    bot.unanswered_questions.clear()

    def go(*fields):
        modal = El(children={bot.SDUI_FIELD_XPATH: list(fields)})
        return bot.answer_sdui_questions(modal, set(), "Remote", "a job"), typed, js_clicks
    go.keys = keys
    return go


def test_configured_text_answer_is_typed(bot, run):
    field, box = text_field("Location (city only)")

    _, typed, _ = run(field)

    assert typed == [(box, "Testville")]
    assert len(run.keys) == 2                          # the city typeahead gets ARROW_DOWN, ENTER
    assert not bot.unanswered_questions


def test_unclassified_required_radio_is_left_untouched_and_reported(bot, run):
    question = "Do you have at least three years of hands-on IT help desk experience?"
    field, options = radio_field(question, ["Yes", "No"])

    run(field)

    assert all(label.clicks == 0 and radio.clicks == 0 for radio, label in options.values())
    assert any(question in item for item in bot.unanswered_questions)


def test_work_authorization_radio_picks_the_configured_option(bot, run):
    field, options = radio_field(AUTH, ["Yes", "No"])

    run(field)

    assert options["Yes"][1].clicks == 1               # the option's <label for=id> takes the click
    assert options["No"][1].clicks == 0
    assert not bot.unanswered_questions


def test_radio_falls_back_to_a_js_click_when_the_label_click_fails(bot, run):
    field, options = radio_field(AUTH, ["Yes", "No"])

    def refuse():
        raise RuntimeError("intercepted")
    options["Yes"][1].click = refuse

    _, _, js_clicks = run(field)

    assert js_clicks == [options["Yes"][0]]


def test_radio_without_an_honest_option_match_is_not_guessed(bot, run, monkeypatch):
    monkeypatch.setattr(bot, "legally_authorized", "Maybe")
    field, options = radio_field(AUTH, ["Yes", "No"])

    run(field)

    assert all(label.clicks == 0 for _, label in options.values())
    assert bot.unanswered_questions


def test_an_already_selected_radio_is_kept(bot, run):
    field, options = radio_field(AUTH, ["Yes", "No"], selected="No")

    run(field)

    assert all(label.clicks == 0 for _, label in options.values())


def test_unrecognised_control_is_reported_not_touched(bot, run):
    mystery = El(componentkey="easyApplyFieldFocus_upload")

    run(mystery)

    assert bot.unanswered_questions == {"easyApplyFieldFocus_upload"}
    assert mystery.clicks == 0


def test_prefilled_text_is_kept_unless_overwriting(bot, run, monkeypatch):
    field, box = text_field("Location (city only)", value="Elsewhere")

    _, typed, _ = run(field)
    assert typed == [] and box.get_attribute("value") == "Elsewhere"

    monkeypatch.setattr(bot, "overwrite_previous_answers", True)
    _, typed, _ = run(field)
    assert typed == [(box, "Testville")]


def test_text_without_a_configured_answer_is_reported(bot, run):
    field, _ = text_field("Current company")

    run(field)

    assert bot.unanswered_questions == {"Current company"}


def test_checkbox_is_never_ticked(bot, run):
    box = El(type="checkbox", id="agree", **{"aria-label": "I agree to the terms"})
    field = El(children={".//input[@type='checkbox']": box}, componentkey="easyApplyFieldFocus_x")

    run(field)

    assert box.clicks == 0
    assert any("I agree to the terms" in item for item in bot.unanswered_questions)


def test_answer_questions_dispatches_to_the_sdui_reader(bot, run, monkeypatch):
    typed = []
    monkeypatch.setattr(bot, "human_type", lambda box, text: typed.append(text))
    field, _ = text_field("Location (city only)")
    modal = El(children={bot.SDUI_FIELD_XPATH: [field]})

    bot.answer_questions(modal, set(), "Remote")

    assert typed == ["Testville"]


def test_unlabelled_checkbox_group_reports_its_heading_question(bot, run):
    '''Live: the ethnicity checkbox group has no aria-label; its question is the field's <p>.'''
    box = El(type="checkbox", id="eth1")
    field = El(children={".//input[@type='checkbox']": box, "./p[1]": El(text="What is your ethnic/racial identity?*")},
               componentkey="easyApplyFieldFocus_x")

    run(field)

    assert box.clicks == 0
    assert any("What is your ethnic/racial identity?" in item for item in bot.unanswered_questions)
    assert not any(item.startswith("Unknown") for item in bot.unanswered_questions)


def test_select_labelled_by_label_for_gets_its_question(bot, run, monkeypatch):
    '''Live: the SDUI <select> has no aria-label; its question is in <label for=id>.'''
    monkeypatch.setattr(bot, "gender", "Male")          # not an option below: must stay unanswered
    sel = El(id="s1")
    field = El(children={".//select": sel, './/label[@for="s1"]': El(text="What is your gender identity?")},
               componentkey="easyApplyFieldFocus_x")

    class FakeSelect:
        def __init__(self, element):
            self.options = [El(text="Select an option"), El(text="Agender")]
            self.first_selected_option = self.options[0]
        def select_by_visible_text(self, text):
            if text not in ("Select an option", "Agender"):
                raise NoSuchElementException(text)

    bot_select = bot.Select
    try:
        bot.Select = FakeSelect
        run(field)
    finally:
        bot.Select = bot_select

    assert any(item.startswith("What is your gender identity?") for item in bot.unanswered_questions)


# --------------------- the user's own screening_answers table ----------------------
def test_screening_table_answers_a_yes_no_question(bot, run, monkeypatch):
    monkeypatch.setattr(bot, "screening_answers", {"18 years of age": "Yes"})
    field, opts = radio_field("Are you 18 years of age or older?", ["Yes", "No"])

    run(field)

    assert opts["Yes"][1].clicks == 1 and opts["No"][1].clicks == 0
    assert not bot.unanswered_questions


def test_screening_table_answer_is_typed_into_a_text_question(bot, run, monkeypatch):
    monkeypatch.setattr(bot, "screening_answers", {"help desk experience": "3"})
    field, box = text_field("How many years of help desk experience do you currently have?")

    _, typed, _ = run(field)

    assert (box, "3") in typed
    assert not bot.unanswered_questions


def test_screening_table_beats_the_built_in_rules(bot, run, monkeypatch):
    '''An explicit answer from the user wins over the generic "years of experience" rule.'''
    monkeypatch.setattr(bot, "years_of_experience", "5")
    monkeypatch.setattr(bot, "screening_answers", {"years of experience": "7"})
    field, box = text_field("How many years of experience do you have?")

    _, typed, _ = run(field)

    assert (box, "7") in typed


def test_screening_phrases_match_whole_words_only(bot, run, monkeypatch):
    '''"age" must not fire inside "manage" or "language".'''
    monkeypatch.setattr(bot, "screening_answers", {"age": "Yes"})
    field, opts = radio_field("Do you manage a team?", ["Yes", "No"])

    run(field)

    assert opts["Yes"][1].clicks == 0
    assert any("Do you manage a team?" in q for q in bot.unanswered_questions)


def test_screening_table_never_ticks_a_checkbox(bot, run, monkeypatch):
    monkeypatch.setattr(bot, "screening_answers", {"i agree": "Yes"})
    box = El(type="checkbox", id="agree", **{"aria-label": "I agree to the terms"})
    field = El(children={".//input[@type='checkbox']": box}, componentkey="easyApplyFieldFocus_x")

    run(field)

    assert box.clicks == 0


@pytest.mark.parametrize("table", [{"18 years": 1}, {"": "Yes"}, ["18 years", "Yes"]])
def test_validator_rejects_a_malformed_screening_table(table, monkeypatch):
    from modules import validator
    monkeypatch.setattr(validator, "screening_answers", table, raising=False)
    with pytest.raises(TypeError):
        validator.validate_questions()


def test_validator_accepts_a_well_formed_screening_table(monkeypatch):
    from modules import validator
    monkeypatch.setattr(validator, "screening_answers", {"18 years of age": "Yes"}, raising=False)
    validator.validate_questions()


def test_a_yes_no_screening_answer_is_never_typed_into_a_text_box(bot, run, monkeypatch):
    '''Live 2026-12-01: "commute" in a ZIP question's explanation typed "Yes" as the ZIP code.'''
    monkeypatch.setattr(bot, "screening_answers", {"commute": "Yes"})
    monkeypatch.setattr(bot, "zipcode", "60601")
    field, box = text_field("What ZIP code do you currently reside in? We use this to match you "
                            "with jobs in your area and minimize commute time.")

    _, typed, _ = run(field)

    assert (box, "60601") in typed
    assert all(text != "Yes" for _, text in typed)


def test_a_yes_no_screening_answer_still_answers_a_radio(bot, run, monkeypatch):
    monkeypatch.setattr(bot, "screening_answers", {"commute": "Yes"})
    field, opts = radio_field("Are you willing to commute to Chicago?", ["Yes", "No"])

    run(field)

    assert opts["Yes"][1].clicks == 1


@pytest.mark.parametrize("question", [
    "Do you have authorization to work in the United States?",
    "Are you eligible to work in the United States?",
])
def test_authorization_wordings_get_the_configured_answer(bot, run, monkeypatch, question):
    monkeypatch.setattr(bot, "screening_answers", {})
    field, opts = radio_field(question, ["Yes", "No"])

    run(field)

    assert opts["Yes"][1].clicks == 1 and opts["No"][1].clicks == 0
