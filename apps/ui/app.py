"""The routes of the ``nightplay ui`` page (ADR-0090).

GET /                     the page, with a token made for this run of the server
GET /api/checks           every check in the results folder, newest first
GET /api/checks/<stamp>   one check: the values that changed, with the triage's answer
GET /api/status           whether a check runs, what it says, and whether the asker is this
                          server's own page (its token): an old tab says so (PM rc6)
POST /api/check           "check the last commit" (HEAD~1 against HEAD), refused unless the
                          request carries the page's token and comes from the page's origin
GET /api/feedback/<stamp>   the feedback given on one check (ADR-0092)
GET /api/feedback-preview   every file the export would write, shown before it is written
POST /api/feedback/<stamp>  keep it, in the game's nightplay\\feedback\\ (token and origin)
POST /api/feedback-export   one zip of all the feedback, to send by hand (token and origin)
GET /api/triage-consent    whether the person said yes to triage (ADR-0121)
POST /api/triage-consent   the yes, from the page only (token and origin)
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from apps.ui.feedback_store import FeedbackStore
from apps.ui.observe_rows import PREFIX, observe_one, observe_rows, sort_key
from apps.ui.results import failed_checks, failed_file, load_check, read_failed
from apps.ui.tapes import RefusedError, TapeShelf
from apps.ui.texts import (
    ANSWERS,
    detail_texts,
    found_text,
    replay_text,
    why,
)
from core.i18n import Msg, t
from core.ports_ui import Request, Response
from core.ui.checks import Check, CheckReadError
from core.ui.feedback import FeedbackError, parse_feedback, value_id

TEMPLATES = Path(__file__).with_name("templates")
STAMP = re.compile(r"^\d{8}-\d{6}(?:-\d+)?$")
TOKEN_HEADER = "X-NightPlay-Token"
JSON = "application/json; charset=utf-8"
HTML = "text/html; charset=utf-8"
# what the page's script shows, in the page's own words
PAGE_WORDS = (
    "UI_MAKE_BUTTON", "UI_MAKE_NOTE", "UI_CHECK_NOTE", "UI_OLD_BUTTON",
    "UI_TITLE", "UI_LIST_HEADING", "UI_COL_AT", "UI_COL_COMMITS", "UI_COL_CHANGED", "UI_COL_REPLAY",
    "UI_UNCOUNTED_HEADING", "UI_COL_WHY",
    "UI_NONE_YET", "UI_DETAIL_HEADING", "UI_DETAIL_LINE", "UI_UNCOUNTED_LINE",
    "UI_COL_RUN", "UI_COL_KEY", "UI_COL_BEFORE",
    "UI_COL_AFTER", "UI_COL_RERUNS", "UI_COL_ANSWER", "UI_COL_REASON", "UI_NO_VALUES", "UI_MISSING",
    "UI_BUTTON", "UI_BUTTON_NOTE", "UI_RUNNING", "UI_DONE", "UI_REFUSED", "UI_BUSY",
    "UI_FAILED", "UI_FB_HEADING", "UI_FB_COL", "UI_MARK_BUG", "UI_MARK_INTENDED",
    "UI_MARK_UNKNOWN", "UI_RECORD_HEADING", "UI_RECORD_NOTE", "UI_RECORD_BUTTON",
    "UI_RECORD_START", "UI_RECORD_BOOT", "UI_FB_ACTED", "UI_FB_ACTED_FIXED",
    "UI_FB_ACTED_CHECKED", "UI_FB_ACTED_LEFT", "UI_FB_ACTED_NONE", "UI_FB_NEXT_CHECK",
    "UI_FB_USEFUL", "UI_FB_REMARK", "UI_FB_SAVE",
    "UI_FB_EXPORT", "UI_FB_SEND_HERE", "UI_FB_KEPT", "UI_FB_KEPT_SAID", "UI_FB_KEPT_SEP",
    "UI_FB_KEPT_USEFUL", "UI_FB_KEPT_REMARK",
    "UI_FB_KEPT_NEXT",
    "UI_FB_EXPORT_NOTE", "UI_FB_NOTHING", "UI_FB_EXPORT_GO", "UI_FB_PREVIEW_HEADING",
    "UI_TAPES_HEADING", "UI_TAPE_COL_NAME", "UI_TAPE_COL_AT", "UI_TAPE_COL_LENGTH",
    "UI_TAPE_COL_SCENES", "UI_TAPE_COL_REPLAY", "UI_TAPE_DELETE", "UI_TAPE_CONFIRM",
    "UI_TAPE_NONE", "UI_TAPE_LOADING", "UI_TAPE_NO_SCENES", "UI_DOCTOR_BUTTON", "UI_DOCTOR_NOTE",
    "UI_STALE_GONE", "UI_STALE_NEW", "UI_RECONNECTING", "UI_RELOADING",
    "UI_STALE_NEW_KEPT", "UI_CONSENT_HEADING", "UI_CONSENT_NOTE", "UI_CONSENT_BUTTON",
    "UI_CONSENT_GIVEN",
)  # fmt: skip


def local_now() -> datetime:
    """This PC's time with its offset: a feedback's updated_at reads like the check's time
    beside it (both local, PM 11/27)."""
    return datetime.now().astimezone()


@dataclass(frozen=True)
class RecordHooks:
    """Recording a play from the page (apps/cli/record_run.py, PM 11/27)."""

    start: Callable[[str], str]
    status: Callable[[], tuple[bool, str]]
    starts: tuple[str, ...]  # geckotch.yaml's starts, by name


@dataclass(frozen=True)
class ConsentHooks:
    """The person's yes to triage (ADR-0121, apps/cli/triage_consent.py)."""

    given: Callable[[], bool]
    give: Callable[[], None]


@dataclass(frozen=True)
class MakeHooks:
    """v6's form on the page (ADR-0121): the tests made by v6's writer and gate, the check made
    with them, and the twin check kept as the old way."""

    ready: Callable[[], bool]  # whether the game has tests to check with
    make: Callable[[], str]  # start making them, in the background
    old_way: Callable[[], str]  # start the twin check


class UiApp:
    def __init__(
        self,
        *,
        results: Path,
        start_check: Callable[[], str],
        check_status: Callable[[], tuple[bool, str]],
        origin: str,
        token: str,
        feedback: FeedbackStore | None = None,
        record: RecordHooks | None = None,
        tapes: TapeShelf | None = None,
        doctor: Callable[[], list[str]] | None = None,
        consent: ConsentHooks | None = None,
        v6: MakeHooks | None = None,
        observe_results: Path | None = None,
    ) -> None:
        self._observe = observe_results
        self._v6 = v6
        self._consent = consent
        self._doctor = doctor
        self._record = record
        self._tapes = tapes
        self._results = results
        self._start = start_check
        self._status = check_status
        self._origin = origin
        self._token = token
        self._feedback = feedback

    def handle(self, request: Request) -> Response:
        path = request.path.split("?", 1)[0]
        if path == "/api/check":
            if request.method != "POST":
                return _text(405)
            return self._press(request)
        if self._v6 is not None and path == "/api/make":
            if request.method != "POST":
                return _text(405)
            return self._make_press(request, self._v6)
        if self._record is not None and path == "/api/record":
            if request.method != "POST":
                return _text(405)
            return self._record_press(request, self._record)
        if self._record is not None and path == "/api/record-status":
            running, text = self._record.status()
            return _json(200, {"running": running, "text": text})
        if self._doctor is not None and path == "/api/doctor":
            if request.method != "POST":
                return _text(405)
            if not self._from_page(request):  # it runs commands on this PC
                return _json(403, {"text": t(Msg.UI_REFUSED)})
            return _json(200, {"lines": self._doctor()})
        if self._consent is not None and path == "/api/triage-consent":
            return self._consent_route(request, self._consent)
        if self._tapes is not None and path == "/api/tapes/delete":
            if request.method != "POST":
                return _text(405)
            return self._delete_tape(request, self._tapes)
        if self._tapes is not None and path == "/api/tapes" and request.method == "GET":
            return _json(200, self._tapes.listing())
        if self._feedback is not None and path == "/api/feedback-export":
            if request.method != "POST":
                return _text(405)
            return self._export(request, self._feedback)
        if self._feedback is not None and path == "/api/feedback-preview":
            if request.method != "GET":
                return _text(405)
            return _json(200, {"files": self._feedback.contents()})  # what the zip would hold
        if self._feedback is not None and path.startswith("/api/feedback/"):
            return self._fb(request, self._feedback, path.removeprefix("/api/feedback/"))
        if request.method != "GET":
            return _text(405)
        if path == "/":
            return Response(200, HTML, self._page().encode("utf-8"))
        if path == "/api/checks":
            return _json(200, self._list())
        if path == "/api/status":
            running, text = self._status()
            # "page": the asker carries this server's token; a tab left from an earlier
            # nightplay ui does not, and then says it is old (a trial game 11/27, PM rc6)
            return _json(200, {"running": running, "text": text,
                               "page": request.header(TOKEN_HEADER) == self._token})  # fmt: skip
        if path.startswith("/api/checks/"):
            return self._one(path.removeprefix("/api/checks/"))
        return _text(404)

    def _from_page(self, request: Request) -> bool:
        # Only the page itself may press: its token, and the browser's word for where it is.
        return (request.header(TOKEN_HEADER) == self._token
                and request.header("Origin") == self._origin)  # fmt: skip

    def _consent_route(self, request: Request, consent: ConsentHooks) -> Response:
        if request.method == "POST":
            if not self._from_page(request):  # the person on the page, not an agent
                return _json(403, {"text": t(Msg.UI_REFUSED)})
            consent.give()
        elif request.method != "GET":
            return _text(405)
        return _json(200, {"given": consent.given()})

    def _fb(self, request: Request, store: FeedbackStore, stamp: str) -> Response:
        check = self._check(stamp)
        if check is None:
            return _text(404)
        if request.method == "GET":
            kept = store.load(stamp)
            if kept is None:
                return _json(200, {"marks": {}, "useful": None, "remark": "", "acted": None,
                                   "next_check": "", "updated_at": ""})  # fmt: skip
            return _json(200, {"marks": {k: v.value for k, v in kept.marks.items()},
                               "useful": kept.useful, "remark": kept.remark,
                               "acted": kept.acted.value if kept.acted else None,
                               "next_check": kept.next_check,
                               "updated_at": kept.updated_at})  # fmt: skip
        if request.method != "POST":
            return _text(405)
        if not self._from_page(request):
            return _json(403, {"text": t(Msg.UI_REFUSED)})
        try:
            feedback = parse_feedback(request.body.decode("utf-8", "replace"), stamp=stamp,
                                      now=local_now())  # fmt: skip
        except FeedbackError as error:
            return _json(400, {"text": t(Msg.UI_FB_BAD, detail=str(error))})
        store.save(feedback)
        return _json(200, {"text": t(Msg.UI_FB_SAVED)})

    def _export(self, request: Request, store: FeedbackStore) -> Response:
        if not self._from_page(request):
            return _json(403, {"text": t(Msg.UI_REFUSED)})
        out = store.export()
        if out is None:
            return _json(409, {"text": t(Msg.UI_FB_NOTHING)})
        return _json(200, {"path": str(out), "text": t(Msg.UI_FB_EXPORTED, path=str(out))})

    def _check(self, stamp: str) -> Check | None:
        file = self._results / f"{stamp}.json"
        if not STAMP.match(stamp) or not file.is_file():
            return None
        try:
            return load_check(file)
        except (OSError, CheckReadError):
            return None

    def _press(self, request: Request) -> Response:
        if not self._from_page(request):
            return _json(403, {"text": t(Msg.UI_REFUSED)})
        running, _ = self._status()
        recording = self._record is not None and self._record.status()[0]
        if running or recording:  # both open Godot: one at a time
            return _json(409, {"text": t(Msg.UI_BUSY if running else Msg.RECORD_BUSY)})
        if self._v6 is None:
            return _json(202, {"text": self._start()})
        if _sent(request).get("way") == "twin":  # the old way, kept (ADR-0121)
            return _json(202, {"text": self._v6.old_way()})
        if not self._v6.ready():
            return _json(409, {"text": t(Msg.UI_MAKE_FIRST)})
        return _json(202, {"text": self._start()})

    def _make_press(self, request: Request, v6: MakeHooks) -> Response:
        if not self._from_page(request):
            return _json(403, {"text": t(Msg.UI_REFUSED)})
        running, _ = self._status()
        recording = self._record is not None and self._record.status()[0]
        if running or recording:  # Godot runs in the gate: one at a time
            return _json(409, {"text": t(Msg.UI_BUSY if running else Msg.RECORD_BUSY)})
        return _json(202, {"text": v6.make()})

    def _delete_tape(self, request: Request, tapes: TapeShelf) -> Response:
        if not self._from_page(request):
            return _json(403, {"text": t(Msg.UI_REFUSED)})
        if self._status()[0] or (self._record is not None and self._record.status()[0]):
            return _json(409, {"text": t(Msg.UI_BUSY)})  # Godot reads the tapes meanwhile
        try:
            sent = json.loads(request.body.decode("utf-8", "replace"))
        except ValueError:
            sent = None
        try:
            said = tapes.delete(sent.get("name") if isinstance(sent, dict) else None)
        except RefusedError:
            return _json(400, {"text": t(Msg.UI_REFUSED)})
        return _json(200, {"text": said})

    def _record_press(self, request: Request, record: RecordHooks) -> Response:
        if not self._from_page(request):
            return _json(403, {"text": t(Msg.UI_REFUSED)})
        try:
            sent = json.loads(request.body.decode("utf-8", "replace"))
        except ValueError:
            sent = None
        start = sent.get("start") if isinstance(sent, dict) else None
        if not isinstance(start, str) or start not in record.starts:
            return _json(400, {"text": t(Msg.UI_REFUSED)})
        if self._status()[0]:
            return _json(409, {"text": t(Msg.UI_BUSY)})
        if record.status()[0]:
            return _json(409, {"text": t(Msg.RECORD_BUSY)})
        return _json(202, {"text": record.start(start)})

    def _list(self) -> dict[str, object]:
        checks, unreadable = [], 0
        for file in sorted(self._results.glob("*.json"), reverse=True):
            try:
                check = load_check(file)
            except (OSError, CheckReadError):
                unreadable += 1
                continue
            row = {k: v for k, v in asdict(check).items() if k != "values"}
            row["changed"] = check.found  # the rows on top of the check (PM 11/27)
            row["changed_text"] = found_text(check) + (
                t(Msg.UI_UNREACHED_SHORT) if check.unreached or check.unreached_lines
                else "")  # fmt: skip
            row["replay_text"] = replay_text(check)
            row["failed"] = False
            checks.append(row)
        for failed in failed_checks(self._results):  # a check that stopped (PM 11/27)
            checks.append({"stamp": failed.stamp, "at": failed.at, "base": failed.base,
                           "head": failed.head, "branches": 0, "changed": 0, "failed": True,
                           "changed_text": t(Msg.UI_FAILED_ROW), "replay_text": "",
                           "replay_diverged": 0})  # fmt: skip
        observed, not_read = observe_rows(self._observe)
        checks += observed
        unreadable += not_read
        checks.sort(key=sort_key, reverse=True)
        return {"checks": checks, "unreadable": unreadable,
                "unreadable_text": t(Msg.UI_UNREADABLE, count=unreadable)}  # fmt: skip

    def _one(self, stamp: str) -> Response:
        if stamp.startswith(PREFIX):  # a check made with the tests (ADR-0121)
            one = observe_one(self._observe, stamp)
            return _json(200, one) if one is not None else _text(404)
        file = self._results / f"{stamp}.json"
        if STAMP.match(stamp) and not file.is_file():
            failed = read_failed(failed_file(self._results, stamp))
            if failed is not None:
                return _json(200, {"stamp": stamp, "at": failed.at, "base": failed.base,
                                   "head": failed.head, "values": [],
                                   "notes": [t(Msg.UI_FAILED_NOTE, reason=failed.reason),
                                             t(Msg.UI_FAILED_NEXT, log=failed.log)]})  # fmt: skip
        if not STAMP.match(stamp) or not file.is_file():
            return _text(404)
        try:
            check = load_check(file)
        except (OSError, CheckReadError):
            return _text(404)
        values = []
        for value in check.values:
            answer, reason = ANSWERS[value.answer]
            values.append({**asdict(value), "id": value_id(value), "answer": value.answer.value,
                           "answer_text": t(answer), "reason_text": t(reason),
                           "counted": value.counted, "why": why(value)})  # fmt: skip
        values.sort(key=lambda v: not v["counted"])  # counted first, each in its order
        return _json(200, {"stamp": check.stamp, "at": check.at, "base": check.base,
                           "head": check.head, "values": values, "found": check.found,
                           **detail_texts(check)})  # fmt: skip

    def _page(self) -> str:
        environment = Environment(loader=FileSystemLoader(TEMPLATES), undefined=StrictUndefined,
                                  autoescape=select_autoescape(["html", "j2"]))  # fmt: skip
        words = {name: t(Msg[name]) for name in PAGE_WORDS}
        return environment.get_template("page.html.j2").render(
            token=self._token,
            words=words,
            feedback=self._feedback is not None,
            tapes=self._tapes is not None,
            doctor=self._doctor is not None,
            consent=self._consent is not None,
            v6=self._v6 is not None,
            starts=list(self._record.starts) if self._record is not None else [],
            # inside a script element: "</" would end it early
            words_json=json.dumps(words, ensure_ascii=False).replace("</", "<\\/"),
        )


def _sent(request: Request) -> dict[str, object]:
    try:
        sent = json.loads(request.body.decode("utf-8", "replace"))
    except ValueError:
        return {}
    return sent if isinstance(sent, dict) else {}


def _json(status: int, data: object) -> Response:
    return Response(status, JSON, json.dumps(data, ensure_ascii=False).encode("utf-8"))


def _text(status: int) -> Response:
    return Response(status, "text/plain; charset=utf-8", str(status).encode("ascii"))
