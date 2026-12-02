'''
Regression tests for the runAiBot.py fixes. Selenium can't drive a real browser here,
so the browser session is stubbed out at import time and the DOM is faked with small
objects that answer find_element / find_elements.

Each test fails if the specific bug it covers comes back.

License: MIT  (https://opensource.org/license/mit)
'''

import os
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


class FakeElement:
    '''Stand-in for a WebElement: `children` maps an XPath/class to what it resolves to.'''

    def __init__(self, text="", value="", children=None):
        self.text = text
        self.value = value
        self.children = children or {}
        self.cleared = False

    def clear(self):
        self.cleared = True
        self.value = ""

    def send_keys(self, keys):
        self.value += str(keys)

    def get_attribute(self, name):
        return self.value if name == "value" else None

    def is_selected(self):
        return False

    def find_element(self, by, locator):
        if locator in self.children:
            return self.children[locator]
        raise NoSuchElementException(locator)

    def find_elements(self, by, locator):
        found = self.children.get(locator)
        if isinstance(found, list):
            return found
        return [found] if found else []


# --------------------------- A: the do_actions UnboundLocalError -------------------
def test_textarea_question_without_an_earlier_text_input(bot, monkeypatch):
    '''A cover-letter textarea used to read do_actions, which only the text branch set.'''
    typed = []
    monkeypatch.setattr(bot, "human_type", lambda target, text: typed.append((target, text)), raising=False)
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)

    textarea = FakeElement()
    question = FakeElement(children={
        ".//textarea": textarea,
        ".//label[@for]": FakeElement(text="Cover letter"),
    })
    modal = FakeElement(children={".//div[@data-test-form-element]": [question]})

    answered = bot.answer_questions(modal, set(), "Remote")   # used to raise UnboundLocalError

    assert len(answered) == 1
    assert textarea.cleared
    assert typed and typed[0][0] is textarea       # L: typed through human_type, not send_keys


def test_text_question_is_typed_through_human_type(bot, monkeypatch):
    typed = []
    monkeypatch.setattr(bot, "human_type", lambda target, text: typed.append((target, text)), raising=False)
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)

    text_input = FakeElement()
    question = FakeElement(children={
        ".//input[@type='text']": text_input,
        ".//label[@for]": FakeElement(text="First name"),
    })
    modal = FakeElement(children={".//div[@data-test-form-element]": [question]})

    bot.answer_questions(modal, set(), "Remote")

    assert typed == [(text_input, bot.first_name)]


# ------------------------------ K: whole-word bad words ----------------------------
@pytest.mark.parametrize("text, words, expected", [
    ("Senior JavaScript Engineer", ["java"], None),          # the #95 bug: java != javascript
    ("Strong Java and Spring experience", ["java"], "java"),
    ("Backend role, ASP.NET Core", [".NET"], ".NET"),        # leading dot must still match
    ("We use .NETWORKING gear", [".NET"], None),
    ("No C2C please", ["No C2C"], "No C2C"),                 # multi-word phrases still work
    ("Must be a US Citizen", ["us citizen"], "us citizen"),  # case insensitive
    ("Rubyists welcome", ["Ruby"], None),
])
def test_find_bad_word_matches_whole_words_only(bot, text, words, expected):
    assert bot.find_bad_word(text, words) == expected


def test_a_javascript_job_is_not_skipped_by_the_bad_word_java(bot, monkeypatch):
    monkeypatch.setattr(bot, "bad_words", ["java"])
    monkeypatch.setattr(bot, "security_clearance", True)     # keep the clearance scan out of it
    monkeypatch.setattr(bot, "current_experience", -1)
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)
    monkeypatch.setattr(bot, "find_by_class",
                        lambda *a, **k: FakeElement(text="Senior JavaScript engineer, React and Node."))

    description, experience, skip, reason, message = bot.get_job_description()

    assert skip is False
    assert description.startswith("Senior JavaScript")


# ------------------------- F: recommended_wait was inverted ------------------------
def test_recommended_filter_wait_is_not_inverted(bot):
    assert bot.recommended_filter_wait(1) == 1    # the default click_gap must still pause
    assert bot.recommended_filter_wait(3) == 1
    assert bot.recommended_filter_wait(0) == 0    # only "no click gap" means no pause


# -------------------- B: an unreadable job description must skip -------------------
def test_unreadable_job_description_skips_the_job(bot, monkeypatch):
    def boom(*args, **kwargs):
        raise NoSuchElementException("jobs-box__html-content")

    monkeypatch.setattr(bot, "find_by_class", boom)
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)

    description, experience, skip, reason, message = bot.get_job_description()

    assert description == "Unknown"
    assert skip is True          # never apply to a job whose description we never read
    assert reason and message


# ------------------ H: a run where nothing applied must not report zeros -----------
def test_non_easy_apply_job_is_counted_as_skipped(bot, monkeypatch):
    monkeypatch.setattr(bot, "easy_apply_only", True)
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)
    monkeypatch.setattr(bot, "skip_count", 0)

    skip, link, tabs = bot.external_apply(object(), "1", "link", "resume", None, "Easy Applied", "shot")

    assert skip is True
    assert bot.skip_count == 1


# --------------------------- C: resilient Easy Apply detection ---------------------
def test_easy_apply_detection_is_an_ordered_fallback_list(bot):
    xpaths = [xpath for _, xpath in bot.easy_apply_locators]
    assert len(xpaths) > 1                                   # fallbacks, not one brittle locator
    # Measured 2026-09-09: `id="jobs-apply-button-id"` is on the real button and is the most
    # stable anchor there is, so it leads. The openSDUIApplyFlow flag was NOT in the captured
    # DOM, so it is kept only as one of the fallbacks.
    assert "jobs-apply-button-id" in xpaths[0]
    assert any("openSDUIApplyFlow=true" in xpath for xpath in xpaths)
    assert not any("artdeco-button--3" in xpath for xpath in xpaths)

    source = open(os.path.join(os.path.dirname(__file__), os.pardir, "runAiBot.py"), encoding="utf-8").read()
    assert "artdeco-button--3" not in source                 # the size token is gone everywhere


# ------------------------------- M: the no-submit flag -----------------------------
def test_stop_before_submit_setting_is_always_defined(bot):
    assert isinstance(bot.stop_before_submit, bool)


# ------------------- N: the React dialog and missing top-card regressions -----------
from selenium.common.exceptions import ElementClickInterceptedException


class _EmptyDriver:
    '''A page on which every lookup misses - the 2026 React render without a top card.'''
    def find_element(self, by, locator):
        raise NoSuchElementException(locator)

    def find_elements(self, by, locator):
        return []

    def execute_script(self, *args, **kwargs):
        return False


def test_check_blacklist_tolerates_missing_top_card_and_company(bot, monkeypatch):
    '''Used to raise ValueError("Failed to find an element with given classes").'''
    monkeypatch.setattr(bot, "driver", _EmptyDriver())
    monkeypatch.setattr(bot, "about_company_bad_words", [])
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)
    monkeypatch.setattr(bot, "sleep", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(bot, "_scroll_job_details_to_bottom", lambda: None, raising=False)

    rejected, companies, top_card = bot.check_blacklist(set(), "1", "Acme", set())

    assert rejected == set()
    assert companies == set()
    assert top_card is None


def test_blacklist_still_checks_the_company_name_when_the_section_is_missing(bot, monkeypatch):
    '''about_company_bad_words also lists company names; the section is not required.'''
    monkeypatch.setattr(bot, "driver", _EmptyDriver())
    monkeypatch.setattr(bot, "about_company_bad_words", ["Crossover"])
    monkeypatch.setattr(bot, "about_company_good_words", [])
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)
    monkeypatch.setattr(bot, "sleep", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(bot, "_scroll_job_details_to_bottom", lambda: None, raising=False)

    with pytest.raises(ValueError, match="Crossover"):
        bot.check_blacklist(set(), "1", "Crossover", set())


class _AboutCompanyDriver(_EmptyDriver):
    '''Only the data-testid anchor matches - the 2026 render has no legacy classes.'''

    def __init__(self, section):
        self.section = section

    def find_elements(self, by, locator):
        if "about-company" in locator:
            return [self.section]
        return []

    def execute_script(self, *args, **kwargs):
        return None


def test_check_blacklist_finds_about_company_by_test_id_when_classes_are_gone(bot, monkeypatch):
    section = FakeElement(text="We build useful things with a very long description.")
    section.is_displayed = lambda: True
    monkeypatch.setattr(bot, "driver", _AboutCompanyDriver(section))
    monkeypatch.setattr(bot, "about_company_bad_words", [])
    monkeypatch.setattr(bot, "about_company_good_words", [])
    monkeypatch.setattr(bot, "scroll_to_view", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(bot, "buffer", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)

    rejected, companies, top_card = bot.check_blacklist(set(), "1", "Acme", set())

    assert rejected == set()
    assert companies == set()
    assert top_card is None


class _CloseButton:
    def __init__(self, dialog):
        self.dialog = dialog

    def is_displayed(self):
        return not self.dialog.closed

    def click(self):
        self.dialog.closed = True


class _Dialog:
    id = "dialog-1"

    def __init__(self):
        self.closed = False

    def is_displayed(self):
        return not self.closed

    def get_attribute(self, name):
        return ""

    def find_element(self, by, locator):
        if not self.closed and "button" in locator:
            return _CloseButton(self)
        raise NoSuchElementException(locator)

    def find_elements(self, by, locator):
        return []


class _DialogDriver(_EmptyDriver):
    def __init__(self, dialog):
        self.dialog = dialog

    def find_elements(self, by, locator):
        return [] if self.dialog.closed else [self.dialog]


def test_dismiss_open_dialogs_closes_the_covering_sheet(bot, monkeypatch):
    dialog = _Dialog()
    monkeypatch.setattr(bot, "driver", _DialogDriver(dialog))
    monkeypatch.setattr(bot, "sleep", lambda *_: None, raising=False)

    assert bot.dismiss_open_dialogs() is True
    assert dialog.closed is True


class _InterceptedOnceButton:
    def __init__(self):
        self.clicks = 0

    def click(self):
        self.clicks += 1
        if self.clicks == 1:
            raise ElementClickInterceptedException("dialog covers the button")


def test_click_apply_button_dismisses_an_intercepting_dialog_and_retries(bot, monkeypatch):
    button = _InterceptedOnceButton()
    dismissed = []
    monkeypatch.setattr(bot, "scroll_to_view", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(bot, "dismiss_open_dialogs", lambda **k: dismissed.append(k) or True, raising=False)

    assert bot.click_apply_button(button) is True
    assert button.clicks == 2          # one intercepted click, one retry after dismissal
    assert dismissed and dismissed[0].get("keep") is button


class _AlwaysInterceptedButton(_InterceptedOnceButton):
    def click(self):
        self.clicks += 1
        raise ElementClickInterceptedException("dialog never goes away")


class _ScriptDriver(_EmptyDriver):
    def __init__(self):
        self.script_clicks = 0

    def execute_script(self, script, *args):
        self.script_clicks += 1
        return None


def test_click_apply_button_falls_back_to_a_script_click(bot, monkeypatch):
    button = _AlwaysInterceptedButton()
    driver = _ScriptDriver()
    monkeypatch.setattr(bot, "driver", driver)
    monkeypatch.setattr(bot, "scroll_to_view", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(bot, "dismiss_open_dialogs", lambda **k: True, raising=False)

    assert bot.click_apply_button(button) is True
    assert driver.script_clicks == 1


class _Scope:
    def __init__(self, button):
        self.button = button

    def find_element(self, by, locator):
        return self.button


class _LookupDriver(_EmptyDriver):
    def __init__(self, document_button):
        self.document_button = document_button

    def find_element(self, by, locator):
        return self.document_button


def test_apply_button_is_read_from_the_top_card_not_the_search_list(bot, monkeypatch):
    top_button, list_button = FakeElement(), FakeElement()
    monkeypatch.setattr(bot, "driver", _LookupDriver(list_button))
    for element in (top_button, list_button):
        element.is_displayed = lambda: True

    found = bot.find_apply_button(".//button", top_card=_Scope(top_button))

    assert found is top_button


def test_time_posted_is_read_without_a_top_card(bot, monkeypatch):
    span = FakeElement(text="3 days ago")
    span.is_displayed = lambda: True
    monkeypatch.setattr(bot, "driver", _LookupDriver(span))

    assert bot.get_time_posted_text(None) == "3 days ago"


def test_easy_apply_detection_recovers_instead_of_clicking_blindly(bot):
    import inspect
    src = inspect.getsource(bot.apply_to_jobs)
    assert "find_apply_button(xpath" in src
    assert "click_apply_button(apply_button)" in src
    assert "easy_apply_button_seen" in src
    assert 'apply_button = try_xp(driver, xpath, False)' not in src


class _ModalDriver(_EmptyDriver):
    def __init__(self, modal):
        self.modal = modal

    def find_elements(self, by, locator):
        if "data-testid='dialog'" in locator or "@role='dialog'" in locator:
            return [self.modal]
        return []


def test_easy_apply_modal_is_recognised_inside_a_native_dialog(bot, monkeypatch):
    '''The 2026 apply sheet is a native <dialog>, so class-only detection missed it.'''
    modal = _TextModal("Submit application")
    monkeypatch.setattr(bot, "driver", _ModalDriver(modal))

    assert bot.easy_apply_modal_is_open() is True
    assert bot._open_dialogs() == []      # never treated as an obstruction to close


class _Confirmation:
    id = "confirmation-1"

    def __init__(self, text):
        self.text = text
        self.closed = False

    def is_displayed(self):
        return not self.closed

    def get_attribute(self, name):
        return ""

    def find_element(self, by, locator):
        if not self.closed and "button" in locator:
            return _CloseButton(self)
        raise NoSuchElementException(locator)

    def find_elements(self, by, locator):
        return []


class _ConfirmationDriver(_EmptyDriver):
    def __init__(self, dialog):
        self.dialog = dialog

    def find_elements(self, by, locator):
        if self.dialog.closed:
            return []
        if "dialog" in locator or "artdeco-modal" in locator:
            return [self.dialog]
        return []


def test_application_sent_confirmation_is_found_and_closed(bot, monkeypatch):
    confirmation = _Confirmation("Your application was sent to Acme Corp.")
    monkeypatch.setattr(bot, "driver", _ConfirmationDriver(confirmation))
    monkeypatch.setattr(bot, "sleep", lambda *_: None, raising=False)

    assert bot.application_sent_confirmation() is confirmation
    assert bot.close_application_confirmation(timeout=0.1) is True
    assert confirmation.closed is True


def test_other_dialogs_are_not_mistaken_for_a_success_confirmation(bot, monkeypatch):
    dialog = _Confirmation("All filters\nEasy Apply\nShow results")
    monkeypatch.setattr(bot, "driver", _ConfirmationDriver(dialog))

    assert bot.application_sent_confirmation() is None
    assert dialog.closed is False


def test_submit_path_waits_for_and_closes_the_confirmation(bot):
    import inspect
    src = inspect.getsource(bot.apply_to_jobs)
    assert "close_application_confirmation()" in src
    assert 'wait_span_click(driver, "Done", 2)' not in src


class _TextModal:
    '''The 2026 apply sheet: no usable class, controls identified by their text only.'''
    id = "text-apply-modal"

    def __init__(self, step_text="Next"):
        self.step_text = step_text

    def is_displayed(self):
        return True

    def get_attribute(self, name):
        return ""       # notably NOT jobs-easy-apply-modal

    def find_elements(self, by, locator):
        visible = lambda element: (setattr(element, "is_displayed", lambda: True) or element)
        if "@aria-label='Submit application'" in locator:
            return [visible(FakeElement())] if self.step_text == "Submit application" else []
        if "normalize-space(.)='Submit application'" in locator:
            return [visible(FakeElement(text="Submit application"))] if self.step_text == "Submit application" else []
        if "starts-with(normalize-space(.), 'Apply to')" in locator:
            return []
        if "Your job application progress" in locator:
            return []
        if "normalize-space(.)='Next'" in locator:
            return [visible(FakeElement(text=self.step_text))] if self.step_text in ("Next", "Review") else []
        if locator in (".//form", ".//input", ".//select", ".//textarea"):
            return [visible(FakeElement())] if locator == ".//form" else []
        return []


def test_apply_sheet_is_recognised_by_next_text_without_any_class(bot, monkeypatch):
    modal = _TextModal("Next")
    monkeypatch.setattr(bot, "driver", _ModalDriver(modal))

    assert bot.easy_apply_modal_is_open() is True
    assert bot._open_dialogs() == []      # it must not be dismissed as an obstruction


def test_submit_application_text_alone_identifies_the_apply_sheet(bot, monkeypatch):
    modal = _TextModal("Submit application")
    monkeypatch.setattr(bot, "driver", _ModalDriver(modal))

    assert bot._is_easy_apply_dialog(modal) is True


def test_intercept_by_the_open_apply_sheet_does_not_dismiss_it(bot, monkeypatch):
    button = _AlwaysInterceptedButton()
    dismissed = []
    monkeypatch.setattr(bot, "scroll_to_view", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(bot, "easy_apply_modal_is_open", lambda: True)
    monkeypatch.setattr(bot, "dismiss_open_dialogs", lambda **k: dismissed.append(k) or True, raising=False)

    assert bot.click_apply_button(button) is True
    assert button.clicks == 1
    assert dismissed == []


def test_find_easy_apply_modal_returns_the_new_text_only_sheet(bot, monkeypatch):
    modal = _TextModal("Next")
    monkeypatch.setattr(bot, "driver", _ModalDriver(modal))
    monkeypatch.setattr(bot, "sleep", lambda *_: None, raising=False)

    assert bot.find_easy_apply_modal(timeout=0.1) is modal


def test_apply_flow_binds_the_detected_modal_not_the_old_class(bot):
    import inspect
    src = inspect.getsource(bot.apply_to_jobs)
    assert "modal = find_easy_apply_modal(" in src
    assert 'modal = find_by_class(driver, "jobs-easy-apply-modal")' not in src
    assert "if modal is None:" in src or "modal is None" in src


# ------------------- O: About Company detection on the 2026 detail pane ------------
class _Node(FakeElement):
    '''A faked DOM node with a parent, for the heading -> container climb.'''

    def __init__(self, text="", parent=None):
        super().__init__(text=text)
        self.parent = parent

    def is_displayed(self):
        return True

    def find_element(self, by, locator):
        if locator == ".." and self.parent is not None:
            return self.parent
        raise NoSuchElementException(locator)


class _FragmentDriver(_EmptyDriver):
    '''Returns elements whose XPath contains a given fragment; everything else misses.'''

    def __init__(self, fragments, script_result=None):
        self.fragments = fragments
        self.script_result = script_result

    def find_elements(self, by, locator):
        for fragment, elements in self.fragments:
            if fragment in locator:
                return elements
        return []

    def execute_script(self, *args, **kwargs):
        return self.script_result


def test_about_company_is_found_by_the_2026_componentkey_anchor(bot, monkeypatch):
    section = _Node("About the company\nWe build useful things for people.")
    monkeypatch.setattr(bot, "driver", _FragmentDriver(
        [("aboutthecompany", [section])]))

    assert bot.find_about_company_section() is section


def test_about_company_climbs_from_a_plain_heading_to_its_description(bot, monkeypatch):
    heading = _Node("About the company")
    box = _Node("About the company\nWe build useful things for people.", parent=None)
    outer = _Node("About the job\nBuild things.\nAbout the company\n"
                  "We build useful things for people.", parent=None)
    heading.parent, box.parent = box, outer
    monkeypatch.setattr(bot, "driver", _FragmentDriver([("self::h1", [heading])]))
    monkeypatch.setattr(bot, "scroll_to_view", lambda *a, **k: None, raising=False)

    section = bot.find_about_company_section()

    assert section is box
    assert "about the job" not in section.text.lower()   # never the whole details pane


def test_about_company_climb_never_absorbs_the_job_description(bot, monkeypatch):
    heading = _Node("About the company")
    pane = _Node("About the job\nBuild things.\nAbout the company\nFollow", parent=None)
    heading.parent = pane
    monkeypatch.setattr(bot, "driver", _FragmentDriver([("self::h1", [heading])]))

    section = bot.find_about_company_section()

    assert section is not pane
    assert "about the job" not in section.text.lower()


def test_about_company_text_falls_back_to_raw_dom_text(bot, monkeypatch):
    monkeypatch.setattr(bot, "driver", _FragmentDriver(
        [], script_result="We build useful things for people."))

    assert bot._read_about_company() == "We build useful things for people."


def test_blacklist_can_reject_from_the_dom_text_fallback(bot, monkeypatch):
    monkeypatch.setattr(bot, "driver", _FragmentDriver(
        [], script_result="Crossover builds useful things."))
    monkeypatch.setattr(bot, "about_company_bad_words", ["Crossover"])
    monkeypatch.setattr(bot, "about_company_good_words", [])
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)
    monkeypatch.setattr(bot, "buffer", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(bot, "scroll_to_view", lambda *a, **k: None, raising=False)

    with pytest.raises(ValueError, match="Crossover"):
        bot.check_blacklist(set(), "1", "Acme", set())
# ------------- N: a results page that never loads is not a closed browser ----------
class _FakeDriver:
    '''Records page loads; saves "screenshots" and serves page source for capture_page.'''
    current_url = "https://www.linkedin.com/jobs/search/?keywords=x"
    page_source = "<html>the page</html>"

    def __init__(self):
        self.visited = []

    def get(self, url):
        self.visited.append(url)

    def save_screenshot(self, path):
        open(path, "wb").close()


def test_listings_timeout_moves_on_to_the_next_search_term(bot, monkeypatch):
    '''TimeoutException is a WebDriverException, so it used to end the whole run as "browser closed".'''
    from selenium.common.exceptions import TimeoutException

    class TimingOutWait:
        def until(self, condition):
            raise TimeoutException()

    driver = _FakeDriver()
    captured = []
    monkeypatch.setattr(bot, "driver", driver)
    monkeypatch.setattr(bot, "wait", TimingOutWait())
    monkeypatch.setattr(bot, "apply_filters", lambda: None)
    monkeypatch.setattr(bot, "get_applied_job_ids", lambda: set())
    monkeypatch.setattr(bot, "capture_page", captured.append)
    monkeypatch.setattr(bot, "randomize_search_order", False)
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)

    bot.apply_to_jobs(["Help Desk", "IT Support"])     # used to raise out of the run

    assert len(driver.visited) == 2
    assert captured == ["No job listings - Help Desk", "No job listings - IT Support"]


def test_capture_page_saves_screenshot_and_html(bot, monkeypatch, tmp_path):
    (tmp_path / "screenshots").mkdir()
    monkeypatch.setattr(bot, "driver", _FakeDriver())
    monkeypatch.setattr(bot, "logs_folder_path", str(tmp_path))
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)

    base = bot.capture_page("No job listings - C/C++ Dev")

    assert "/" not in base                                   # a search term can't break the path
    saved = sorted(p.name for p in (tmp_path / "screenshots").iterdir())
    assert saved == [base + ".html", base + ".png"]
    assert (tmp_path / "screenshots" / (base + ".html")).read_text(encoding="utf-8") == "<html>the page</html>"


def test_capture_page_failure_never_raises(bot, monkeypatch):
    class BrokenDriver:
        def save_screenshot(self, path):
            raise OSError("disk full")

    monkeypatch.setattr(bot, "driver", BrokenDriver())
    assert bot.capture_page("anything") == "Not Available"


# ---------- O: React description is found by its heading and read in full ---------
def test_description_found_by_heading_and_read_past_the_more_clip(bot, monkeypatch):
    '''The AboutTheJob componentkey became a UUID; and .text drops what "... more" clips.'''
    full = "About the job\nRequirements\nActive Secret clearance required"

    class Pane:
        text = "About the job\nRequirements\n… more"      # what Selenium's .text sees

    class Driver:
        def find_elements(self, by, xpath):
            return [Pane()] if xpath == bot.ABOUT_THE_JOB_XPATH else []

        def execute_script(self, script, element):
            assert "innerText" in script
            return full

    monkeypatch.setattr(bot, "driver", Driver())

    assert bot.JOB_DESCRIPTION_XPATHS[0] == bot.ABOUT_THE_JOB_XPATH
    assert "About the job" in bot.ABOUT_THE_JOB_XPATH
    text = bot.find_job_description_text()
    assert text == full
    assert bot.find_bad_word(text, bot.clearance_terms)      # the filter can see it


# -------- P: the apply button is never taken from outside this job's top card -------
def test_apply_button_is_not_searched_page_wide(bot, monkeypatch):
    '''A page-wide match can be ANOTHER job's Easy Apply in the results list.'''
    class Button:
        def is_displayed(self):
            return True

    class Scope:
        def __init__(self, has_button):
            self.has_button = has_button

        def find_element(self, by, xpath):
            if self.has_button:
                return Button()
            raise NoSuchElementException(xpath)

    monkeypatch.setattr(bot, "driver", Scope(has_button=True))     # results list has one
    monkeypatch.setattr(bot, "_open_dialogs", lambda: [])

    monkeypatch.setattr(bot, "get_jobs_top_card", lambda: None)
    assert bot.find_apply_button(bot.apply_button_xpath) is None

    assert bot.find_apply_button(bot.apply_button_xpath, Scope(has_button=False)) is None
    assert bot.find_apply_button(bot.apply_button_xpath, Scope(has_button=True)) is not None


# ------- Q: easy_apply_only always skips, even with no pagination (React page) -------
def test_non_easy_apply_job_is_skipped_without_pagination(bot, monkeypatch):
    '''No pagination used to fall through to the external-apply click and log a failure.'''
    monkeypatch.setattr(bot, "easy_apply_only", True)
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)
    monkeypatch.setattr(bot, "log_apply_controls", lambda: None)
    monkeypatch.setattr(bot, "skip_count", 0)
    monkeypatch.setattr(bot, "failed_count", 0)
    monkeypatch.setattr(bot, "find_apply_button", lambda *a, **k: pytest.fail("must not look for an apply button"))

    class NoLimitBanner:
        def find_element(self, by, value):
            raise NoSuchElementException(value)

    monkeypatch.setattr(bot, "driver", NoLimitBanner())

    skip, link, tabs = bot.external_apply(None, "1", "link", "resume", None, "Easy Applied", "shot")

    assert skip is True
    assert bot.skip_count == 1
    assert bot.failed_count == 0


def test_react_details_pane_is_a_top_card_that_excludes_the_results_list(bot):
    xpath = bot.JOB_DETAILS_PANE_XPATH
    assert bot.TOP_CARD_XPATHS[-1] == xpath                  # last: older layouts win first
    assert "About the job" in xpath
    assert "job-card-component-ref-" in xpath and "data-occludable-job-id" in xpath


# ----------------- R: search filters ride in the search URL -------------------
def _search_settings(bot, monkeypatch, **overrides):
    settings = dict(search_location="", date_posted="", sort_by="", experience_level=[], job_type=[],
                    on_site=[], easy_apply_only=False, under_10_applicants=False)
    settings.update(overrides)
    for name, value in settings.items():
        monkeypatch.setattr(bot, name, value)


def test_search_url_carries_every_filter_linkedin_accepts_in_the_url(bot, monkeypatch):
    from urllib.parse import parse_qs, urlsplit
    _search_settings(bot, monkeypatch, search_location="Chicago, Illinois, United States",
                     date_posted="Past week", sort_by="Most recent",
                     experience_level=["Entry level", "Associate", "Mid-Senior level"],
                     job_type=["Full-time", "Contract"], on_site=["On-site", "Hybrid", "Remote"],
                     easy_apply_only=True, under_10_applicants=True)

    query = parse_qs(urlsplit(bot.search_url("C# Help Desk")).query)

    assert query == {"keywords": ["C# Help Desk"], "location": ["Chicago, Illinois, United States"],
                     "f_TPR": ["r604800"], "sortBy": ["DD"], "f_E": ["2,3,4"], "f_JT": ["F,C"],
                     "f_AL": ["true"], "f_EA": ["true"]}       # all three workplace types: no f_WT


def test_search_url_leaves_out_filters_that_are_not_set(bot, monkeypatch):
    _search_settings(bot, monkeypatch, date_posted="Any time")
    assert bot.search_url("Help Desk") == "https://www.linkedin.com/jobs/search/?keywords=Help+Desk"


# ------- S: the SDUI dialog renders its page late; wait for a step button -------
def test_wait_for_form_step_waits_for_a_late_next_button(bot, monkeypatch):
    '''Looking once missed a Next button that rendered a moment later; the job was abandoned.'''
    class Button:
        def is_displayed(self):
            return True

    class LateModal:
        calls = 0
        def find_elements(self, by, xpath):
            LateModal.calls += 1
            return [Button()] if LateModal.calls > 3 and xpath == bot.next_button_xpath else []

    monkeypatch.setattr(bot, "driver", object())
    assert bot.wait_for_form_step(LateModal(), timeout=3) is True


def test_wait_for_form_step_gives_up_when_no_step_button_appears(bot, monkeypatch):
    class EmptyModal:
        def find_elements(self, by, xpath):
            return []

    monkeypatch.setattr(bot, "driver", object())
    assert bot.wait_for_form_step(EmptyModal(), timeout=0.6) is False


# ---------------- T: resume upload on the SDUI form (no name="file") ----------------
class _FileInput:
    def __init__(self, context, modal, shows_name=True):
        self.context, self.modal, self.shows_name, self.sent = context, modal, shows_name, []

    def send_keys(self, path):
        self.sent.append(path)
        if self.shows_name:
            self.modal.text += "\nresume.pdf"


class _ResumeModal:
    def __init__(self, text=""):
        self.text, self.inputs = text, []

    def find_elements(self, by, xpath):
        return self.inputs if xpath == ".//input[@type='file']" else []


@pytest.fixture
def resume_env(bot, monkeypatch):
    captured = []
    monkeypatch.setattr(bot, "driver", types.SimpleNamespace(execute_script=lambda js, el: el.context))
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)
    monkeypatch.setattr(bot, "capture_page", captured.append)
    monkeypatch.setattr(bot, "resume_step_captured", False)
    return captured


def test_resume_is_uploaded_through_an_unnamed_file_input(bot, resume_env):
    modal = _ResumeModal("Resume\nUpload resume")
    upload = _FileInput("Resume Upload resume", modal)
    modal.inputs = [upload]

    uploaded, shown = bot.upload_resume(modal, "all resumes/default/resume.pdf")

    assert uploaded is True and shown == "resume.pdf"
    assert upload.sent and upload.sent[0].endswith("resume.pdf")


def test_cover_letter_input_is_never_given_the_resume(bot, resume_env):
    modal = _ResumeModal("Cover letter\nUpload")
    cover = _FileInput("Cover letter Upload", modal)
    modal.inputs = [cover]

    uploaded, shown = bot.upload_resume(modal, "all resumes/default/resume.pdf")

    assert cover.sent == []
    assert (uploaded, shown) == (False, "Previous resume")


def test_upload_that_linkedin_never_shows_is_not_reported_as_uploaded(bot, resume_env, monkeypatch):
    class InstantWait:
        def __init__(self, driver, timeout): pass
        def until(self, condition):
            if not condition(None): raise bot.TimeoutException()
    monkeypatch.setattr(bot, "WebDriverWait", InstantWait)
    modal = _ResumeModal("Resume")
    modal.inputs = [_FileInput("Resume", modal, shows_name=False)]

    assert bot.upload_resume(modal, "all resumes/default/resume.pdf") == (False, "Previous resume")


def test_resume_step_without_an_input_is_captured_once(bot, resume_env):
    modal = _ResumeModal("Select or upload a resume in DOC, DOCX, or PDF format")

    bot.upload_resume(modal, "resume.pdf")
    bot.upload_resume(modal, "resume.pdf")

    assert resume_env == ["Resume step, upload not found"]


def test_an_older_resume_with_a_similar_name_does_not_count_as_the_upload(bot, resume_env, monkeypatch):
    '''"tech_support_resume.pdf" was already attached; it contains "resume.pdf" as a substring.'''
    class InstantWait:
        def __init__(self, driver, timeout): pass
        def until(self, condition):
            if not condition(None): raise bot.TimeoutException()
    monkeypatch.setattr(bot, "WebDriverWait", InstantWait)
    modal = _ResumeModal("Resume\ntech_support_resume.pdf")
    modal.inputs = [_FileInput("Resume", modal, shows_name=False)]

    assert bot.upload_resume(modal, "all resumes/default/resume.pdf") == (False, "Previous resume")


# ------- U: SDUI resume step = radios of resumes already on LinkedIn, no file input -------
STORED_RESUMES = ".//fieldset[@role='radiogroup']//input[@type='radio' and @aria-label]"


class _StoredResume:
    def __init__(self, name, rid, selected=False):
        self.name, self.id, self.selected = name, rid, selected

    def get_attribute(self, attr):
        return {"aria-label": self.name, "id": self.id}.get(attr)

    def is_selected(self):
        return self.selected


class _RadioLabel:
    def __init__(self, radio):
        self.radio, self.clicks = radio, 0

    def click(self):
        self.clicks += 1
        self.radio.selected = True


class _ResumeStep(_ResumeModal):
    '''A resume step: stored resumes as radios, an "Upload resume" button, no file input.'''
    def __init__(self, radios, text="Resume*\nSelect or upload a resume\nUpload resume"):
        super().__init__(text)
        self.radios = radios
        self.labels = {f'.//label[@for="{r.id}"]': _RadioLabel(r) for r in radios}

    def find_elements(self, by, xpath):
        if xpath == STORED_RESUMES:
            return self.radios
        if xpath in self.labels:
            return [self.labels[xpath]]
        return super().find_elements(by, xpath)

    def find_element(self, by, xpath):
        found = self.find_elements(by, xpath)
        if not found:
            raise NoSuchElementException(xpath)
        return found[0]


def test_configured_resume_is_selected_from_the_stored_list(bot, resume_env):
    old = _StoredResume("tech_support_resume.pdf", "r1", selected=True)
    mine = _StoredResume("resume.pdf", "r2")
    step = _ResumeStep([old, mine])

    assert bot.upload_resume(step, "all resumes/default/resume.pdf") == (True, "resume.pdf")
    assert mine.selected and step.labels['.//label[@for="r2"]'].clicks == 1


def test_missing_stored_resume_keeps_linkedins_choice_and_says_so(bot, resume_env):
    old = _StoredResume("tech_support_resume.pdf", "r1", selected=True)
    step = _ResumeStep([old])

    assert bot.upload_resume(step, "all resumes/default/resume.pdf") == (False, "Previous resume")
    assert old.selected and all(label.clicks == 0 for label in step.labels.values())


def test_yes_no_radio_groups_are_not_mistaken_for_the_resume_list(bot, resume_env):
    '''A questions page has radio groups too; it must not block the file-input upload.'''
    question = _StoredResume("Are you 18 years of age or older?", "q1")
    step = _ResumeStep([question], text="Resume")
    upload = _FileInput("Resume", step)
    step.inputs = [upload]

    assert bot.upload_resume(step, "all resumes/default/resume.pdf") == (True, "resume.pdf")
    assert upload.sent


# ------- V: a pause nobody can answer must never become a silent submit -------
@pytest.mark.parametrize("stop, pause, interactive, expected", [
    (True,  False, False, True),    # explicit dry run
    (True,  True,  True,  True),    # dry run wins over the pause
    (False, True,  False, True),    # control panel / background: pause impossible -> dry run
    (False, True,  True,  False),   # terminal: the pause dialog guards each submit
    (False, False, False, False),   # user asked for unattended submits
])
def test_unanswerable_pause_turns_the_run_into_a_dry_run(bot, stop, pause, interactive, expected):
    assert bot.must_stop_before_submit(stop, pause, interactive) is expected


# ------- W: the React search page gets no click-based filters at all -------
def test_react_search_page_clicks_no_filters(bot, monkeypatch):
    '''Clicking "Full-time" as page text hit a job's "✓ Full-time" badge and hung the run.'''
    monkeypatch.setattr(bot, "driver", types.SimpleNamespace(current_url="https://www.linkedin.com/jobs/search-results/?keywords=x"))
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)
    monkeypatch.setattr(bot, "dismiss_open_dialogs", lambda *a, **k: True)
    monkeypatch.setattr(bot, "pause_after_filters", False)
    for clicker in ("set_search_location", "wait_span_click", "multi_sel_noWait", "boolean_button_click"):
        monkeypatch.setattr(bot, clicker, lambda *a, **k: pytest.fail("no filter may be clicked on the React page"))

    bot.apply_filters()


def test_filters_without_a_url_parameter_are_reported(bot, monkeypatch):
    for name in ("salary", "companies", "location", "industry", "job_function", "job_titles",
                 "benefits", "commitments", "in_your_network", "fair_chance_employer"):
        monkeypatch.setattr(bot, name, [] if name not in ("salary", "in_your_network", "fair_chance_employer") else ("" if name == "salary" else False))
    assert bot.filters_missing_from_url() == []
    monkeypatch.setattr(bot, "companies", ["Acme"])
    assert bot.filters_missing_from_url() == ["companies"]


@pytest.mark.parametrize("workplaces, f_wt, reported", [
    (["Remote"], ["2"], False),
    (["On-site", "Hybrid", "Remote"], None, False),   # all three = unfiltered, as intended
    (["On-site", "Hybrid"], None, True),              # can't express two: searched unfiltered, reported
])
def test_workplace_filter_is_sent_only_for_a_single_type(bot, monkeypatch, workplaces, f_wt, reported):
    """Live 2026-12-01: f_WT=1,3,2 turned the search into Remote-only (the page keeps the last value)."""
    from urllib.parse import parse_qs, urlsplit
    _search_settings(bot, monkeypatch, on_site=workplaces)
    for name in ("salary", "companies", "location", "industry", "job_function", "job_titles",
                 "benefits", "commitments"):
        monkeypatch.setattr(bot, name, "" if name == "salary" else [])
    monkeypatch.setattr(bot, "in_your_network", False)
    monkeypatch.setattr(bot, "fair_chance_employer", False)

    assert parse_qs(urlsplit(bot.search_url("x")).query).get("f_WT") == f_wt
    assert bool(bot.filters_missing_from_url()) is reported


# ------- X: a logged-out session is detected on the React login page -------
@pytest.mark.parametrize("url, logged_in", [
    ("https://www.linkedin.com/feed/?trk=x", True),
    ("https://www.linkedin.com/login", False),                       # no redirect: no session
    ("https://www.linkedin.com/uas/login?session_redirect=x", False),
    ("https://www.linkedin.com/checkpoint/challenge/abc", False),     # security check
    ("https://www.linkedin.com/authwall?trk=x", False),
])
def test_login_check_reads_the_url_before_guessing(bot, monkeypatch, url, logged_in):
    '''Live 2026-12-01: logged out on the React login page, the bot "assumed" it was logged in.'''
    monkeypatch.setattr(bot, "driver", types.SimpleNamespace(current_url=url))
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)
    monkeypatch.setattr(bot, "try_linkText", lambda *a, **k: False)   # the React page has no such links
    monkeypatch.setattr(bot, "try_xp", lambda *a, **k: False)

    assert bot.is_logged_in_LN() is logged_in


# ------- Y: jobs whose posted pay is under the minimum salary are skipped -------
@pytest.mark.parametrize("lines, expected", [
    (["Technical Analyst, ServiceNow CMDB / ITSM", "Northwestern Medicine", "Chicago, IL (Hybrid)",
      "$39.27/hr - $51.04/hr", "22 company alumni work here", "Easy Apply"], ("$39.27/hr - $51.04/hr", 106163)),
    (["Service Desk Analyst", "Insight Global", "$20/hr - $23/hr", "4 benefits"], ("$20/hr - $23/hr", 47840)),
    (["IT Support Engineer", "Phillip Capital Inc.", "$65K/yr - $80K/yr", "6 benefits"], ("$65K/yr - $80K/yr", 80000)),
    (["Desktop Support Specialist", "GTN Solutions", "$27/hr"], ("$27/hr", 56160)),
    (["ERP Support Analyst", "Talently", "$95K/yr - $105K/yr"], ("$95K/yr - $105K/yr", 105000)),
    (["$4,000/mo \u2013 $5,000/mo"], ("$4,000/mo \u2013 $5,000/mo", 60000)),
    (["Help Desk", "Acme", "Chicago, IL (On-site)", "Easy Apply"], None),
    (["Help Desk", "Acme", "$5K sign-on bonus"], None),
    (["Help Desk", "Acme", "\u20ac50K/yr"], None),
    (["Help Desk", "Acme", "$30/yr - $34/yr"], None),            # live: hourly pay labelled yearly
    (["Help Desk", "Acme", "$24.04/yr - $31.25/yr"], None),
])
def test_card_pay_reads_the_top_of_the_posted_pay(bot, lines, expected):
    assert bot.card_pay(lines) == expected


@pytest.mark.parametrize("setting, floor", [("$60,000+", 60000), ("$100,000+", 100000), ("", None)])
def test_salary_floor_is_the_digits_of_the_setting(bot, monkeypatch, setting, floor):
    monkeypatch.setattr(bot, "salary", setting)
    assert bot.salary_floor() == floor


class _PayCard:
    def __init__(self, text):
        self.text = text
        self.tag_name = "div"

    def get_attribute(self, name):
        return "job-card-component-ref-42" if name == "componentkey" else None

    def find_elements(self, by, locator):
        return []

    def is_displayed(self):
        return True


@pytest.mark.parametrize("salary, pay_line, skipped", [
    ("$60,000+", "$20/hr - $23/hr", True),      # tops out at $47,840
    ("$60,000+", "$65K/yr - $80K/yr", False),
    ("$60,000+", "$25/hr - $35/hr", False),     # the top ($72,800) reaches the minimum
    ("$60,000+", None, False),                  # unknown pay is not low pay
    ("", "$20/hr - $23/hr", False),             # no minimum set
])
def test_job_under_the_minimum_salary_is_skipped_before_it_is_opened(bot, monkeypatch, salary, pay_line, skipped):
    card = _PayCard("\n".join(["Service Desk Analyst", "Insight Global", "Chicago, IL (On-site)"]
                              + ([pay_line] if pay_line else []) + ["Easy Apply"]))
    opened, printed = [], []
    monkeypatch.setattr(bot, "salary", salary)
    monkeypatch.setattr(bot, "driver", object())
    monkeypatch.setattr(bot, "scroll_to_view", lambda *a, **k: None)
    monkeypatch.setattr(bot, "open_job_details", lambda *a: opened.append(a))
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: printed.append(" ".join(map(str, a))))
    monkeypatch.setattr(bot, "buffer", lambda *a, **k: None)

    *_, skip = bot.get_job_main_details(card, set(), set())

    assert skip is skipped
    assert bool(opened) is not skipped      # a skipped job costs no page load
    if skipped:
        assert any("up to $47,840 a year), under your $60,000+ minimum" in line for line in printed)


# ------- Z: jobs outside the listed locations are skipped -------
@pytest.mark.parametrize("locations, card_location, skipped", [
    (["Chicago"], "Chicago, IL (Hybrid)", False),
    (["Chicago"], "Greater Chicago Area (Hybrid)", False),
    (["Chicago"], "Schaumburg, IL (On-site)", True),
    (["Chicago"], "United States (Remote)", False),      # remote has no commute
    (["Chicago", "Oak Brook"], "Oak Brook, IL (On-site)", False),
    (["Brook"], "Oak Brook, IL (On-site)", False),       # whole word: "Brook" is a word of "Oak Brook"
    (["Oak"], "Oak Park, IL (On-site)", False),
    (["Oak Brook"], "Brook Park, OH (On-site)", True),   # not a whole-phrase match
    (["Chicago"], "Chicagoland (On-site)", True),        # "Chicago" is not a whole word of "Chicagoland"
    ([], "Schaumburg, IL (On-site)", False),             # no list, no filter
])
def test_job_outside_your_locations_is_skipped_before_it_is_opened(bot, monkeypatch, locations, card_location, skipped):
    card = _PayCard("\n".join(["Service Desk Analyst", "Insight Global", card_location, "Easy Apply"]))
    opened, printed = [], []
    monkeypatch.setattr(bot, "location", locations)
    monkeypatch.setattr(bot, "salary", "")
    monkeypatch.setattr(bot, "driver", object())
    monkeypatch.setattr(bot, "scroll_to_view", lambda *a, **k: None)
    monkeypatch.setattr(bot, "open_job_details", lambda *a: opened.append(a))
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: printed.append(" ".join(map(str, a))))
    monkeypatch.setattr(bot, "buffer", lambda *a, **k: None)

    *_, skip = bot.get_job_main_details(card, set(), set())

    assert skip is skipped
    assert bool(opened) is not skipped      # a skipped job costs no page load
    logged = [line for line in printed if "not one of your locations" in line]
    assert bool(logged) is skipped
    if skipped and locations == ["Chicago"] and "Schaumburg" in card_location:
        assert logged[0].startswith('Skipping "Service Desk Analyst | Insight Global": in Schaumburg, IL, '
                                    'not one of your locations (Chicago).')


# ------- AA: LinkedIn's daily Easy Apply limit is read from its visible text -------
@pytest.fixture
def limit_env(bot, monkeypatch):
    '''No limit reached yet, log lines captured, no real waiting.'''
    printed = []
    monkeypatch.setattr(bot, "dailyEasyApplyLimitReached", False)
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: printed.append(" ".join(map(str, a))))
    monkeypatch.setattr(bot, "sleep", lambda *_: None, raising=False)
    monkeypatch.setattr(bot, "get_jobs_top_card", lambda: None)
    monkeypatch.setattr(bot, "driver", _EmptyDriver())
    return printed


def test_daily_limit_in_the_details_pane_is_noticed_and_logged(bot, monkeypatch, limit_env):
    pane = _Node("Service Desk Analyst\nInsight Global\n"
                 "You\u2019ve reached today\u2019s Easy Apply limit. Great effort applying today.\nSave")
    monkeypatch.setattr(bot, "get_jobs_top_card", lambda: pane)

    assert bot.check_daily_limit("on the job's details pane") is True
    assert bot.dailyEasyApplyLimitReached is True
    assert limit_env == ["LinkedIn says the daily Easy Apply limit is reached (on the job's details pane): "
                         "\"You\u2019ve reached today\u2019s Easy Apply limit. Great effort applying today.\""]


def test_daily_limit_in_the_easy_apply_dialog_is_noticed(bot, monkeypatch, limit_env):
    dialog = _Node("Apply to Insight Global\n"
                   "We limit daily submissions to help ensure each application gets the right attention.\n"
                   "Save this job and continue applying tomorrow.")
    monkeypatch.setattr(bot, "driver", _FragmentDriver([("//dialog[@open]", [dialog])]))

    assert bot.check_daily_limit("after clicking Easy Apply") is True
    assert bot.dailyEasyApplyLimitReached is True


def test_no_limit_message_changes_nothing(bot, monkeypatch, limit_env):
    '''Words like "daily" and "limit" in a description or form are not the message.'''
    pane = _Node("About the job\nMonitor daily submissions and keep tickets under the SLA limit.")
    form = _Node("Apply to Insight Global\nContact info\nNext")
    monkeypatch.setattr(bot, "get_jobs_top_card", lambda: pane)
    monkeypatch.setattr(bot, "driver", _FragmentDriver([("//dialog[@open]", [form])]))

    assert bot.check_daily_limit("on the job's details pane") is False
    assert bot.dailyEasyApplyLimitReached is False
    assert limit_env == []


@pytest.mark.parametrize("text, hit", [
    ("You have exceeded the daily application limit.", True),          # classic inline message
    ("YOU\u2019VE  REACHED TODAY\u2019S\nEASY APPLY LIMIT", True),     # case, spacing, curly quote
    ("We limit daily submissions to help ensure...", True),
    ("Easy Apply limit", False),
    ("You've reached today's Easy Apply limits page", False),          # whole phrase only
    ("", False),
])
def test_limit_phrases_match_whole_phrases_only(bot, text, hit):
    assert bot.mentions_daily_limit(text) is hit


def test_limit_message_after_submit_means_not_applied(bot, monkeypatch, limit_env):
    refused = _Node("You've reached today's Easy Apply limit.")
    monkeypatch.setattr(bot, "driver", _FragmentDriver([("//dialog[@open]", [refused])]))

    assert bot.wait_for_daily_limit_after_submit(timeout=0.1) is True
    assert bot.application_sent_confirmation() is None
    assert bot.dailyEasyApplyLimitReached is True


def test_application_sent_after_submit_is_not_a_limit(bot, monkeypatch, limit_env):
    sent = _Node("Your application was sent to Insight Global")
    monkeypatch.setattr(bot, "driver", _FragmentDriver([("//dialog[@open]", [sent])]))

    assert bot.wait_for_daily_limit_after_submit(timeout=5) is False
    assert bot.dailyEasyApplyLimitReached is False


def test_non_easy_apply_path_reads_the_limit_by_text_not_the_classic_class(bot, monkeypatch, limit_env):
    monkeypatch.setattr(bot, "easy_apply_only", True)
    monkeypatch.setattr(bot, "skip_count", 0)
    monkeypatch.setattr(bot, "log_apply_controls", lambda: None)
    pane = _Node("Insight Global\nYou've reached today's Easy Apply limit.")
    monkeypatch.setattr(bot, "get_jobs_top_card", lambda: pane)

    skip, *_ = bot.external_apply(None, "1", "link", "resume", None, "Easy Applied", "shot")

    assert skip is True
    assert bot.dailyEasyApplyLimitReached is True


def test_apply_loop_checks_for_the_limit_before_the_click_and_after_submit(bot):
    import inspect
    src = inspect.getsource(bot.apply_to_jobs)
    assert src.index('check_daily_limit("on the job\'s details pane")') < src.index("for how, xpath in easy_apply_locators:")
    assert 'check_daily_limit("after clicking Easy Apply")' in src
    assert "wait_for_daily_limit_after_submit()" in src
    assert "except DailyLimitReached" in src
