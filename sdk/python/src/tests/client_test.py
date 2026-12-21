# MIT License

# Copyright (c) 2026 René-Jean Corneille

# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:

# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.

# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""Client tests against a patched requests.Session, and against a live server.

The tests marked ``integration`` need the live server. The rest need none.
Setup lives in conftest.py, and this file holds only assertions.
"""

import warnings
from collections import deque
from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
import requests
from fraise_sdk import (
    FraiseAPIError,
    FraiseClient,
    FraiseError,
    FraiseWarning,
    Interval,
    When,
)
from fraise_sdk.constants import (
    DEFAULT_BACKOFF_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    MAX_BACKOFF_SECONDS,
)
from fraise_sdk.errors import FraiseQueryError
from fraise_sdk.models import Catalogue, CatalogueEntry, GraphStats
from fraise_sdk.providers import Anchor, Context


def test_closing_closes_the_session_the_client_owns(session):
    """Leaving the context manager closes the session the client created."""
    with FraiseClient():
        pass
    session.close.assert_called_once_with()


def test_an_injected_session_is_left_open(respond, no_hits):
    """A session passed in stays open. The caller owns it and closes it."""
    injected = MagicMock()
    respond(injected, no_hits)
    with FraiseClient(session=injected):
        pass
    injected.close.assert_not_called()


def test_remember_posts_expected_query(session, query_url):
    """remember posts one query: the graph, the quoted fact and its topic."""
    FraiseClient().remember("the parrot is turquoise", graph=3, topics=["color"])
    session.post.assert_called_once_with(
        query_url,
        json={"query": "remember@3 'the parrot is turquoise' topic:color"},
        timeout=DEFAULT_TIMEOUT_SECONDS,
    )


def test_remember_with_vector_sends_parameters(session, sent):
    """A vector travels out of band.

    The query names ``vec:$v``, and the parameters carry the vector.
    """
    FraiseClient().remember("kingfisher is blue", graph=6, vector=[0.5, 0.5])
    assert sent(session) == {
        "query": "remember@6 'kingfisher is blue' vec:$v",
        "parameters": {"v": [0.5, 0.5]},
    }


def test_a_bare_string_topic_is_rejected_before_any_request(session):
    """``topics="color"`` never reaches the wire.

    The builder refuses a bare string where a sequence is wanted. The client
    raises that error before posting. The server would accept the
    letter-by-letter expansion and file the fact under one anchor per
    character. A recall by the anchor the caller named would never find it. So
    the only useful answer is to fail in the caller's own stack trace.
    """
    with pytest.raises(FraiseQueryError, match="did you mean"):
        FraiseClient().remember("the parrot is turquoise", topics="color")
    session.post.assert_not_called()


def test_recall_parses_hits(session, respond, sent):
    """recall sends its keywords and clauses and parses the hits in the server's order."""
    respond(
        session,
        {
            "results": {
                "count": 2,
                "hits": [
                    {
                        "value": "mars is the red planet",
                        "score": 1.0,
                        "timestamp": "2026-01-01T00:00:00Z",
                    },
                    {
                        "value": "venus is hot",
                        "score": 0.42,
                        "timestamp": "2026-01-01T00:00:00Z",
                    },
                ],
            }
        },
    )
    result = FraiseClient().recall("mars", "venus", graph=7, top=10)

    assert sent(session)["query"] == "recall@7 mars venus top:10"
    assert result.count == 2
    assert [h.value for h in result] == ["mars is the red planet", "venus is hot"]
    assert result.hits[0].score == 1.0
    assert bool(result) is True


@pytest.mark.parametrize(
    "keywords, kwargs",
    [
        (["polly"], {"entities": ["polly"], "depth": 2}),
        ([], {"query": "where does the parrot sleep", "topics": ["birds"], "top": 3}),
        (["kettle"], {"graph": 4, "vector": [0.5, 0.5]}),
        (["anna"], {"since": date(2023, 5, 1), "until": When("regatta")}),
    ],
)
def test_explain_sends_the_recall_behind_the_explain_prefix(
    session, query_url, keywords, kwargs
):
    """explain posts exactly what recall posts, prefixed, to the same route.

    The two share one builder, so an explanation is always of the ranking
    recall would return. If they sent different recalls or vectors, the
    breakdown would explain a different question. The prefix is the only
    difference, and it travels in the statement, not in the route.
    """
    client = FraiseClient()
    client.recall(*keywords, **kwargs)
    client.explain(*keywords, **kwargs)

    recalled, explained = session.post.call_args_list
    assert recalled.args == explained.args == (query_url,)
    prefixed = recalled.kwargs["json"] | {
        "query": f"explain {recalled.kwargs['json']['query']}"
    }
    assert explained.kwargs == recalled.kwargs | {"json": prefixed}


def test_explain_returns_the_blocks_of_every_hit_and_of_the_query(
    session, respond, explain_response
):
    """Each hit carries its seed flag and contributions, the result the search's.

    The recorded recall seeded from two text matches and reached the third
    fact through the graph alone, which ranks first, so the seed flags read
    in that order.
    """
    respond(session, explain_response)

    result = FraiseClient().explain("polly", entities=["polly"], depth=2)

    assert result.count == 3
    assert [hit.explain.seed for hit in result.hits if hit.explain] == [
        False,
        True,
        True,
    ]
    assert all(hit.explain and hit.explain.contributions for hit in result.hits)
    assert result.explain is not None
    assert result.explain.background == 0.30753008221644496
    assert result.explain.terms == ["polli"]


def test_an_explained_recall_of_an_empty_graph_is_marked_empty(
    session, respond_no_content
):
    """A 204 carries no body, so an explained recall of an empty graph has no block.

    The server answers it as it answers any recall of a graph that holds
    nothing. ``empty`` is what tells the caller why nothing came back, and
    ``explain`` stays ``None``, because there was no search to report on.
    """
    respond_no_content(session)

    result = FraiseClient().explain("polly")

    assert result.empty is True
    assert result.hits == []
    assert result.explain is None


@pytest.mark.parametrize(
    "keywords, kwargs",
    [
        (["polly"], {"entities": ["polly"], "depth": 2}),
        ([], {"query": "where does the parrot sleep", "topics": ["birds"], "top": 3}),
        (["kettle"], {"graph": 4, "vector": [0.5, 0.5]}),
        (["anna"], {"since": date(2023, 5, 1), "until": When("regatta")}),
    ],
)
def test_describe_sends_the_recall_query_with_describe_in_front(
    session, query_url, keywords, kwargs
):
    """describe posts what recall posts, ``describe`` in front, to the same route.

    The three share one path, so a catalogue always pictures the search recall
    would run. If describe sent a different query string, vector or timeout,
    the shape a caller reads would be the shape of a different search.
    """
    client = FraiseClient()
    client.recall(*keywords, **kwargs)
    client.describe(*keywords, **kwargs)

    recalled, described = session.post.call_args_list
    assert recalled.args == described.args == (query_url,)
    query = recalled.kwargs["json"]["query"]
    assert described.kwargs == recalled.kwargs | {
        "json": recalled.kwargs["json"] | {"query": f"describe {query}"}
    }


def test_describe_of_a_graph_alone_needs_no_seed(session, query_url):
    """``describe(graph=3)`` posts the bare describe, where recall would refuse.

    Nothing to search from is the describe of the whole graph, so the client
    sends it as it is and leaves the answer to the server.
    """
    FraiseClient().describe(graph=3)

    session.post.assert_called_once_with(
        query_url,
        json={"query": "describe recall@3"},
        timeout=DEFAULT_TIMEOUT_SECONDS,
    )


@pytest.mark.parametrize(
    "keywords, kwargs, want",
    [
        (
            ["anna"],
            {"until": When("regatta")},
            {
                "query": "describe recall@6 anna until:(when regatta vec:$vuntil)",
                "parameters": {"vuntil": [7.0] * 4},
            },
        ),
        (
            ["anna"],
            {"until": When("regatta"), "embed": False},
            {"query": "describe recall@6 anna until:(when regatta)"},
        ),
        (
            ["anna"],
            {"until": When("regatta"), "embed": True},
            {
                "query": "describe recall@6 anna until:(when regatta vec:$vuntil) vec:$v",
                "parameters": {"v": [4.0] * 4, "vuntil": [7.0] * 4},
            },
        ),
        ([], {"topics": ["sport"]}, {"query": "describe recall@6 topic:sport"}),
        ([], {}, {"query": "describe recall@6"}),
    ],
)
def test_describe_embeds_only_when_asked(
    session, sent, callable_embedder, keywords, kwargs, want
):
    """A describe sends a vector of its own only when ``embed=True`` asks for one.

    A vector ranks every fact that holds one, so a describe sent with one would
    describe every such fact instead of the facts its words match. A configured
    embedder therefore leaves the describe's text alone unless the call asks.
    Its whens are encoded as a recall's are, unless ``embed=False`` turns the
    embedder off: a when answers with its best match, and without its vector
    that can be another fact, so the describe would count a window the recall
    does not search. The embedder returns the length of what it encodes, so
    ``anna`` is 4 and ``regatta`` 7.
    """
    FraiseClient(embedder=callable_embedder()).describe(*keywords, graph=6, **kwargs)

    assert sent(session) == want


def test_describe_parses_the_catalogue(session, respond, sent, describe_response):
    """A recorded describe parses into a Catalogue, each anchor an entry, each time a span.

    The counts, the order the server listed the anchors in and every span
    arrive typed. The happened span has no end, because one fact has not
    ended. The said span ends at a written moment, because the fact given no
    times was said when it was written.
    """
    respond(session, describe_response)

    catalogue = FraiseClient().describe(entities=["polly"])

    may = {day: datetime(2023, 5, day, tzinfo=timezone.utc) for day in (1, 7, 8, 10)}
    first, second, last = (
        datetime(2026, 11, 15, 13, 37, 6, micro, tzinfo=timezone.utc)
        for micro in (377159, 378198, 378845)
    )
    assert sent(session)["query"] == "describe recall@0 entity:polly"
    assert catalogue == Catalogue(
        graph=0,
        scope="entity:polly",
        facts=3,
        anchors=4,
        happened=Interval(start=may[1], end=None),
        said=Interval(start=may[8], end=last),
        written=Interval(start=first, end=last),
        topics=[
            CatalogueEntry(
                value="diet",
                facts=1,
                happened=Interval(start=may[1], end=None),
                said=Interval(start=may[10], end=may[10]),
                written=Interval(start=second, end=second),
            ),
            CatalogueEntry(
                value="sounds",
                facts=1,
                happened=Interval(start=may[7], end=may[8]),
                said=Interval(start=may[8], end=may[8]),
                written=Interval(start=first, end=first),
            ),
        ],
        entities=[
            CatalogueEntry(
                value="polly",
                facts=3,
                happened=Interval(start=may[1], end=None),
                said=Interval(start=may[8], end=last),
                written=Interval(start=first, end=last),
            ),
            CatalogueEntry(
                value="kitchen",
                facts=1,
                happened=Interval(start=last, end=last),
                said=Interval(start=last, end=last),
                written=Interval(start=last, end=last),
            ),
        ],
    )
    assert bool(catalogue) is True


def test_describe_of_an_empty_graph_is_marked_empty(session, respond_no_content):
    """A 204 gives an empty catalogue of the graph asked about, marked ``empty``.

    The status line says the graph holds nothing, and a 204 has no body to
    name the graph. The catalogue names it anyway, from the call, so a caller
    describing several graphs can tell which one is empty.
    """
    respond_no_content(session)

    catalogue = FraiseClient().describe(graph=8)

    assert catalogue == Catalogue(
        graph=8, scope="", facts=0, anchors=0, topics=[], entities=[], empty=True
    )
    assert bool(catalogue) is False


def test_describe_surfaces_server_warnings(
    session, respond, sent, warned_describe_response
):
    """A server warning on a describe is listed on the catalogue and emitted.

    The armed response is ``describe recall@0 ferry the``, recorded. It ran and
    reached nothing, and the server flagged the stop word that can never
    match. The graph holds facts, so the catalogue is not ``empty``: the query
    is what to change. The warning names the caller's line, not the SDK's.
    """
    respond(session, warned_describe_response)

    with pytest.warns(FraiseWarning, match="is a stop word") as record:
        catalogue = FraiseClient().describe("ferry", "the")

    assert sent(session)["query"] == "describe recall@0 ferry the"
    assert record[0].filename == __file__
    assert catalogue.warnings == warned_describe_response["warnings"]
    assert catalogue.facts == 0
    assert catalogue.empty is False


def test_recall_empty_results(session):
    """A populated graph that matched nothing is an empty, falsey result.

    ``empty`` is False here. It reports on the graph, not on the result set.
    This graph holds facts the query missed, so rephrasing is worth a try.
    Compare the 204 test below, where rephrasing would never have helped.
    """
    result = FraiseClient().recall("nothingindexed")
    assert result.count == 0
    assert list(result) == []
    assert bool(result) is False
    assert result.empty is False


def test_recall_of_an_empty_graph_is_marked_empty(session, respond_no_content):
    """A 204 means the graph searched holds nothing. It carries no body.

    The difference is in the status line. A client that parsed only the body
    would report this the same as the miss above. The result is still a
    RecallResult, so a caller reading before its first write needs no None
    check.
    """
    respond_no_content(session)

    result = FraiseClient().recall("nothingindexed")

    assert result.empty is True
    assert result.count == 0
    assert list(result) == []
    assert bool(result) is False


def test_a_bodiless_204_reaches_query_as_an_empty_body(session, respond_no_content):
    """The raw escape hatch answers a 204 with ``{}`` rather than raising.

    ``query`` returns the decoded body, and a 204 has none, so ``{}`` is the
    truthful answer. To tell an empty graph from a miss, use ``recall``. It
    reads the status, which ``query`` does not return.
    """
    respond_no_content(session)

    assert FraiseClient().query("recall nothingindexed") == {}


def test_remember_accepts_the_write_acknowledgement(session, respond):
    """A write is answered with its own shape, not a recall's envelope.

    The server acknowledges with ``{"status": "ok"}``, so a stored fact never
    reads like a recall that matched nothing. The client must accept that
    body without reaching for ``results``, which it does not carry.
    """
    respond(session, {"status": "ok"})

    assert FraiseClient().remember("the parrot is turquoise") is None


def test_recall_surfaces_server_warnings(session, respond, server_warning):
    """A server warning reaches the caller on two channels.

    It is listed on the result for code to read. It is also emitted as a
    FraiseWarning, so it shows by default with no code changes. The armed
    response mimics ``recall ferry the``. The query ran and returned hits, but
    the server flagged a stop word that can never match. Warnings ride beside
    the results and do not replace them.
    """
    respond(
        session,
        {
            "results": {
                "count": 1,
                "hits": [{"value": "the ferry docks at dawn", "score": 1.0}],
            },
            "warnings": [server_warning],
        },
    )

    with pytest.warns(FraiseWarning, match="is a stop word") as record:
        result = FraiseClient().recall("ferry", "the")

    assert record[0].filename == __file__
    assert result.warnings == [server_warning]
    assert result.count == 1


def test_a_reserved_word_keyword_warns_at_the_callers_line(session, sent):
    """``recall("since", "7d")`` is sent quoted and warns before it is sent.

    The query builder raises the warning several calls below this line, yet it
    names this file. The caller's own call is the line they can change. A
    warning that pointed into the SDK would leave them looking for it.
    """
    with pytest.warns(FraiseWarning, match="is a reserved word") as record:
        FraiseClient().recall("since", "7d")

    assert record[0].filename == __file__
    assert sent(session)["query"] == "recall@0 'since' 7d"


def test_recall_without_warnings_is_silent(session):
    """A response with no warnings field yields an empty list and emits nothing.

    The common, clean path must stay quiet. A caller who escalates warnings to
    errors must not be tripped by clean queries.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        result = FraiseClient().recall("zebras")

    assert result.warnings == []


def test_raw_query_emits_server_warnings(session, respond, server_warning):
    """The raw query() escape hatch emits FraiseWarning too.

    Warnings are emitted on the path every request takes. So query() and the
    typed helpers share one channel without plumbing of their own.
    """
    respond(
        session, {"results": {"count": 0, "hits": []}, "warnings": [server_warning]}
    )

    with pytest.warns(FraiseWarning, match="is a stop word"):
        body = FraiseClient().query("recall@0 ferry the")

    assert body["warnings"] == [server_warning]


def test_api_error_surfaces_server_message(session, respond):
    """A non-2xx answer raises FraiseAPIError with the status and the server's message."""
    respond(session, {"error": "could not parse query"}, status_code=400)
    with pytest.raises(FraiseAPIError) as excinfo:
        FraiseClient().recall("bogus")
    assert excinfo.value.status_code == 400
    assert "could not parse query" in excinfo.value.message


def test_an_error_with_a_non_json_body_still_raises(session, respond):
    """An error status with a non-JSON body still raises FraiseAPIError.

    The error carries the raw text, so a proxy's HTML error page reaches the
    caller instead of being swallowed.
    """
    response = respond(session, {}, status_code=502)
    response.json.side_effect = ValueError("not json")
    response.text = "<html>bad gateway</html>"
    with pytest.raises(FraiseAPIError) as excinfo:
        FraiseClient().recall("anything")
    assert excinfo.value.status_code == 502
    assert "bad gateway" in excinfo.value.message


def test_unreachable_server_raises_fraise_error(session):
    """A connection failure raises FraiseError saying the server could not be reached."""
    session.post.side_effect = requests.ConnectionError("refused")
    with pytest.raises(FraiseError, match="could not reach fraise"):
        FraiseClient().recall("anything")


def test_timed_out_server_raises_a_distinct_fraise_error(session):
    """A timeout gets its own message, which names the timeout.

    It reads differently from a plain connection failure. It points at the fix
    (raise ``timeout=``) instead of saying "could not reach fraise".
    """
    session.post.side_effect = requests.Timeout("timed out")
    with pytest.raises(FraiseError, match="timed out") as excinfo:
        FraiseClient(timeout=5.0).recall("anything")
    assert "could not reach fraise" not in str(excinfo.value)
    assert "5.0s" in str(excinfo.value)


@pytest.mark.parametrize("status", [429, 503])
@pytest.mark.parametrize(
    "call, args",
    [
        (FraiseClient.recall, ("ferry",)),
        (FraiseClient.remember, ("the ferry left at noon",)),
        (FraiseClient.query, ("recall@0 ferry",)),
    ],
)
def test_a_shed_request_is_sent_again_after_a_backoff(
    session, respond, sleep, no_hits, call, args, status
):
    """A 429 or a 503 is sent again, a write as a read, after the first backoff.

    The server answers both before it queues the query, so the query has not
    run: a remember sent again cannot store its fact twice. The retry carries
    the same payload, and its answer is the call's.
    """
    shed = respond(session, {"error": "retry later"}, status_code=status)
    answered = respond(session, no_hits)
    session.post.side_effect = [shed, answered]

    call(FraiseClient(), *args)

    first, second = session.post.call_args_list
    assert first.kwargs == second.kwargs
    sleep.assert_called_once_with(DEFAULT_BACKOFF_SECONDS)


def test_waits_double_up_to_the_bound_and_the_last_answer_raises(
    session, respond, sleep
):
    """Each wait doubles the last, none passes the bound, and a spent retry raises.

    A 10-second backoff over three retries asks for 10, 20 and 40 seconds, and
    the last is held to the 30-second bound. When the retries run out, the
    server's last answer reaches the caller as a FraiseAPIError, never as an
    empty result.
    """
    respond(session, {"error": "server overloaded, retry later"}, status_code=429)

    with pytest.raises(FraiseAPIError) as excinfo:
        FraiseClient(retries=3, backoff=10.0).recall("ferry")

    assert excinfo.value.status_code == 429
    assert session.post.call_count == 4
    assert [c.args for c in sleep.call_args_list] == [
        (10.0,),
        (20.0,),
        (MAX_BACKOFF_SECONDS,),
    ]


@pytest.mark.parametrize("backoff, last_wait", [(0.0, 0.0), (0.5, MAX_BACKOFF_SECONDS)])
def test_retries_past_a_floats_range_still_end_in_a_fraise_api_error(
    session, respond, sleep, backoff, last_wait
):
    """A retry count past 1024 waits as the bound allows and never overflows.

    The 1025th doubling is past the largest float, so a wait computed from it
    raised OverflowError, an error a caller catching FraiseError never sees.
    Every wait stays the one the bound allows, and the spent retries raise the
    server's last answer as for any other count.
    """
    respond(session, {"error": "server overloaded, retry later"}, status_code=429)

    with pytest.raises(FraiseAPIError) as excinfo:
        FraiseClient(retries=1100, backoff=backoff).recall("ferry")

    assert excinfo.value.status_code == 429
    assert session.post.call_count == 1101
    sleep.assert_called_with(last_wait)


@pytest.mark.parametrize(
    "header, wait",
    [
        ("2", 2.0),
        ("Wed, 21 Oct 2015 07:28:00 GMT", 0.0),
        ("soon", DEFAULT_BACKOFF_SECONDS),
    ],
)
def test_a_retry_after_sets_the_wait(session, respond, sleep, no_hits, header, wait):
    """A Retry-After in seconds or as a date sets the wait; an unreadable one is ignored.

    A date already past asks for no wait. A header the client cannot read
    leaves its own backoff in place rather than failing the call.
    """
    shed = respond(session, {"error": "server shutting down"}, status_code=503)
    shed.headers = {"Retry-After": header}
    answered = respond(session, no_hits)
    session.post.side_effect = [shed, answered]

    FraiseClient().recall("ferry")

    sleep.assert_called_once_with(wait)


def test_a_retry_after_past_the_bound_raises_at_once(session, respond, sleep):
    """A Retry-After longer than the bound raises without waiting.

    Retrying sooner would ignore what the server asked, and waiting it out
    would block the caller past the bound the client keeps to.
    """
    shed = respond(
        session, {"error": "server overloaded, retry later"}, status_code=429
    )
    shed.headers = {"Retry-After": "120"}

    with pytest.raises(FraiseAPIError) as excinfo:
        FraiseClient().recall("ferry")

    assert excinfo.value.status_code == 429
    session.post.assert_called_once()
    sleep.assert_not_called()


@pytest.mark.parametrize(
    "kwargs, status",
    [
        ({"retries": 0}, 429),
        ({"retries": 0}, 503),
        ({}, 400),
        ({}, 500),
        ({}, 502),
    ],
)
def test_a_request_is_sent_once_unless_shed_and_retrying(
    session, respond, sleep, kwargs, status
):
    """Retrying off, or any error but a 429 or a 503, raises on the first answer.

    Only those two say the query never ran. A 500 or a proxy's 502 may come
    after it ran, so sending a write again could store it twice.
    """
    respond(session, {"error": "no"}, status_code=status)

    with pytest.raises(FraiseAPIError) as excinfo:
        FraiseClient(**kwargs).remember("the ferry left at noon")

    assert excinfo.value.status_code == status
    session.post.assert_called_once()
    sleep.assert_not_called()


def test_health_is_true_on_200(session, respond_get):
    """A 200 from the health endpoint answers True."""
    respond_get(session, {"status": "ok"})
    assert FraiseClient().health() is True


def test_health_is_false_on_a_non_200(session, respond_get):
    """A non-200 answers False, because degraded is not healthy."""
    respond_get(session, {}, status_code=503)
    assert FraiseClient().health() is False


def test_health_is_false_when_unreachable(session):
    """A transport error is swallowed into False, never raised.

    health() is the probe callers use to decide whether to bother, so it has
    to answer even when nothing is listening.
    """
    session.get.side_effect = requests.ConnectionError("refused")
    assert FraiseClient().health() is False


def test_server_version_reads_the_health_field(session, respond_get):
    """The version travels in the health endpoint's ``version`` field."""
    respond_get(session, {"status": "ok", "version": "0.1.0"})
    assert FraiseClient().server_version() == "0.1.0"


def test_server_version_is_none_when_unreachable(session):
    """An unreachable server reports no version rather than raising."""
    session.get.side_effect = requests.ConnectionError("refused")
    assert FraiseClient().server_version() is None


def test_server_version_is_none_on_a_non_200(session, respond_get):
    """An error status yields None, even when the body carries a version.

    An error page's claims are not the server's.
    """
    respond_get(session, {"version": "0.1.0"}, status_code=500)
    assert FraiseClient().server_version() is None


def test_server_version_is_none_on_a_non_json_body(session, respond_get):
    """A body that fails to decode, such as a proxy's HTML error page, yields None."""
    response = respond_get(session, {})
    response.json.side_effect = ValueError("not json")
    assert FraiseClient().server_version() is None


@pytest.mark.parametrize("body", [{}, {"version": ""}, {"version": 3}, []])
def test_server_version_is_none_without_a_usable_version_field(
    session, respond_get, body
):
    """A decoded body without a non-empty string version yields None.

    This covers servers that predate version reporting, and bodies of an
    unexpected shape.
    """
    respond_get(session, body)
    assert FraiseClient().server_version() is None


def test_check_compatibility_warns_when_the_version_is_unknown(session):
    """No readable version warns and answers False instead of guessing."""
    session.get.side_effect = requests.ConnectionError("refused")
    with pytest.warns(UserWarning, match="could not determine"):
        assert FraiseClient().check_compatibility() is False


def test_check_compatibility_strict_raises_when_the_version_is_unknown(session):
    """strict=True turns the unknown-version warning into a FraiseError."""
    session.get.side_effect = requests.ConnectionError("refused")
    with pytest.raises(FraiseError, match="could not determine"):
        FraiseClient().check_compatibility(strict=True)


@pytest.mark.parametrize("version", ["0.3.7", "99.0.0", "0.0.9", "0.1", "abc", "x.y.z"])
def test_check_compatibility_warns_outside_the_supported_range(
    session, respond_get, version
):
    """A version outside SUPPORTED_SERVER warns and answers False, never raises.

    That holds above the range, below it, and for a version too mangled to
    parse.
    """
    respond_get(session, {"version": version})
    with pytest.warns(UserWarning, match="outside this SDK's supported range"):
        assert FraiseClient().check_compatibility() is False


def test_check_compatibility_strict_raises_outside_the_supported_range(
    session, respond_get
):
    """strict=True turns the out-of-range warning into a FraiseError."""
    respond_get(session, {"version": "99.0.0"})
    with pytest.raises(FraiseError, match="outside this SDK's supported range"):
        FraiseClient().check_compatibility(strict=True)


@pytest.mark.parametrize("version", ["0.4.1", "v0.4.15", "v0.4.0"])
def test_check_compatibility_accepts_a_supported_version(session, respond_get, version):
    """An in-range version answers True with no warning.

    A ``v`` prefix is spelling, not incompatibility. The literals sit inside
    SUPPORTED_SERVER and must move with it, like the live-server test below.
    """
    respond_get(session, {"version": version})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert FraiseClient().check_compatibility() is True


def test_stats_returns_one_row_per_graph_in_id_order(
    session, respond_get, stats_url, stats_response
):
    """Each graph's snapshot becomes one row, in id order, the empty graph kept.

    Keeping graph 1's row of zeros makes the list's length the server's graph
    count. It also puts every row at its graph's id. ``order`` and ``size``
    arrive renamed to what they count.
    """
    respond_get(session, stats_response)

    stats = FraiseClient().stats()

    session.get.assert_called_once_with(stats_url, timeout=DEFAULT_TIMEOUT_SECONDS)
    assert stats == [
        GraphStats(
            id=0,
            vertices=4,
            edges=3,
            nodes=7,
            vectors=0,
            forest_entries=0,
            relevance="bm25",
        ),
        GraphStats(
            id=1,
            vertices=0,
            edges=0,
            nodes=0,
            vectors=0,
            forest_entries=0,
            relevance="bm25",
        ),
        GraphStats(
            id=2,
            vertices=1,
            edges=0,
            nodes=1,
            vectors=1,
            forest_entries=1,
            relevance="bm25",
        ),
    ]


def test_stats_raises_on_an_error_status(session, respond_get):
    """A non-2xx answer raises FraiseAPIError rather than reading as no graphs.

    An empty list would say the server holds nothing. A caller checking a
    restore must not be told that when the read failed.
    """
    respond_get(session, {"error": "internal error"}, status_code=500)
    with pytest.raises(FraiseAPIError) as excinfo:
        FraiseClient().stats()
    assert excinfo.value.status_code == 500
    assert "internal error" in excinfo.value.message


def test_stats_raises_when_unreachable(session):
    """A transport failure raises FraiseError, where health() would answer False."""
    session.get.side_effect = requests.ConnectionError("refused")
    with pytest.raises(FraiseError, match="could not reach fraise"):
        FraiseClient().stats()


def test_stats_is_sent_again_when_shed(session, respond_get, sleep, stats_response):
    """A shed stats read is retried as a query is, and the retry's rows returned."""
    shed = respond_get(session, {"error": "server shutting down"}, status_code=503)
    answered = respond_get(session, stats_response)
    session.get.side_effect = [shed, answered]

    got = FraiseClient().stats()

    assert len(got) == len(stats_response["graphs"])
    assert session.get.call_count == 2


def test_configured_embedder_encodes_remember_value(session, sent, callable_embedder):
    """With an embedder, remember encodes the fact itself and sends its vector."""
    embedder = callable_embedder()
    FraiseClient(embedder=embedder).remember("the parrot is turquoise", graph=6)
    assert sent(session) == {
        "query": "remember@6 'the parrot is turquoise' vec:$v",
        "parameters": {"v": [23.0] * 4},  # len("the parrot is turquoise")
    }
    embedder.assert_called_once_with("the parrot is turquoise")


def test_configured_embedder_encodes_recall_keywords(session, sent, callable_embedder):
    """Without a query phrase, recall encodes its keywords joined by spaces."""
    embedder = callable_embedder()
    FraiseClient(embedder=embedder).recall("kingfisher", "blue", graph=6)
    assert sent(session)["query"] == "recall@6 kingfisher blue vec:$v"
    embedder.assert_called_once_with("kingfisher blue")


def test_recall_query_phrase_overrides_keywords_for_embedding(
    session, sent, callable_embedder
):
    """With a query phrase, the phrase is what gets encoded.

    The question itself travels as one quoted phrase term ahead of the
    keywords, never as bare words the grammar could read as clauses.
    """
    embedder = callable_embedder()
    FraiseClient(embedder=embedder).recall(
        "zzznomatch", graph=6, query="a sleepy kitten in the sun"
    )
    embedder.assert_called_once_with("a sleepy kitten in the sun")
    assert (
        sent(session)["query"]
        == "recall@6 'a sleepy kitten in the sun' zzznomatch vec:$v"
    )


@pytest.mark.parametrize(
    "kwargs, query, parameters",
    [
        (
            {"until": When("regatta")},
            "recall@6 anna until:(when regatta vec:$vuntil) vec:$v",
            {"v": [4.0] * 4, "vuntil": [7.0] * 4},
        ),
        (
            {"since": When("regatta", query="charity event")},
            "recall@6 anna since:(when 'charity event' regatta vec:$vsince) vec:$v",
            {"v": [4.0] * 4, "vsince": [13.0] * 4},
        ),
        (
            {"until": When("regatta"), "vector": [0.5]},
            "recall@6 anna until:(when regatta vec:$vuntil) vec:$v",
            {"v": [0.5], "vuntil": [7.0] * 4},
        ),
        (
            {"until": When(topics=["sport"])},
            "recall@6 anna until:(when topic:sport) vec:$v",
            {"v": [4.0] * 4},
        ),
        (
            {"until": When("regatta"), "embed": False},
            "recall@6 anna until:(when regatta)",
            None,
        ),
    ],
)
def test_configured_embedder_encodes_a_when_as_its_own_vector(
    session, sent, callable_embedder, kwargs, query, parameters
):
    """A when's text is encoded as a recall's is and bound under its bound's name.

    The embedder returns the length of what it encodes, so each vector names
    the text it came from: ``anna`` is 4, ``regatta`` 7, ``charity event`` 13.
    A when's query phrase wins over its keywords, as a recall's does. An
    explicit ``vector`` is the recall's alone, and the when keeps its own. A
    when with no text to encode, anchored only, is sent without one, and
    ``embed=False`` skips the when as it skips the recall. Unencoded, a when
    worded differently from its fact matches nothing, and the recall it
    bounds returns no hits.
    """
    FraiseClient(embedder=callable_embedder()).recall("anna", graph=6, **kwargs)
    want = {"query": query}
    if parameters is not None:
        want["parameters"] = parameters
    assert sent(session) == want


def test_explicit_vector_wins_over_embedder(session, sent, callable_embedder):
    """An explicit vector is sent as given, and the embedder is not called."""
    embedder = callable_embedder()
    FraiseClient(embedder=embedder).remember("x is y", graph=6, vector=[0.1, 0.2])
    assert sent(session)["parameters"] == {"v": [0.1, 0.2]}
    embedder.assert_not_called()


def test_embed_false_skips_a_configured_embedder(session, sent, callable_embedder):
    """``embed=False`` stores the fact without a vector, embedder or not."""
    embedder = callable_embedder()
    FraiseClient(embedder=embedder).remember("x is y", graph=6, embed=False)
    assert "parameters" not in sent(session)
    embedder.assert_not_called()


def test_embed_true_without_embedder_raises(session):
    """``embed=True`` on a client with no embedder raises rather than sending no vector."""
    with pytest.raises(FraiseError, match="no embedder"):
        FraiseClient().remember("x is y", embed=True)


def test_no_embedder_sends_no_vector(session, sent):
    """A client without an embedder sends no vector parameters."""
    FraiseClient().remember("x is y", graph=6)
    assert "parameters" not in sent(session)


def test_embedder_object_is_called_through_its_embed_method(session, sent):
    """An Embedder is called through ``embed``, not ``__call__``, which only delegates."""
    embedder = MagicMock()
    embedder.embed.return_value = [1.0, 2.0, 3.0]
    FraiseClient(embedder=embedder).remember("hello world", graph=6)
    assert sent(session)["parameters"] == {"v": [1.0, 2.0, 3.0]}
    embedder.embed.assert_called_once_with("hello world")
    embedder.assert_not_called()


def test_configured_extractor_files_the_fact_under_its_anchors(
    session, sent, callable_extractor
):
    """Extracted anchors follow the given ones, and the text is stored verbatim.

    The extractor reads the text exactly as passed, apostrophe included. It
    reads it in the empty context of a graph that holds nothing yet. Of what it
    finds, "travel" was given already and "Anne" was given in another casing.
    The server lowercases anchors, so both would be repeats and are dropped.
    "Lisbon airport" is not one plain word, so it is quoted.
    """
    extractor = callable_extractor()
    FraiseClient(extractor=extractor).remember(
        "Anne's flight lands at Lisbon airport", topics=["travel"], entities=["anne"]
    )

    extractor.assert_called_once_with(
        "Anne's flight lands at Lisbon airport", Context()
    )
    assert sent(session)["query"] == (
        "remember@0 'Anne''s flight lands at Lisbon airport' "
        "topic:travel topic:trips entity:anne entity:'Lisbon airport'"
    )


@pytest.mark.parametrize(
    "behaviour",
    [
        {"side_effect": RuntimeError("rate limited")},
        {"side_effect": FraiseError("anchor extraction answer unparseable")},
        {"return_value": None},
        {"return_value": ["travel"]},
    ],
)
def test_a_failed_extraction_costs_the_anchors_never_the_fact(session, sent, behaviour):
    """Whatever goes wrong in the extractor, the fact is still stored.

    A raised error, or an answer that is not a list of anchors, leaves the
    fact with only the anchors it was given. A FraiseWarning names the failure
    at the caller's line. Losing a message to its tagging would be the worse
    trade, because the anchors only help find a fact that has to exist.
    """
    extractor = MagicMock(**behaviour)
    del extractor.extract
    with pytest.warns(FraiseWarning, match="anchor extraction failed") as record:
        FraiseClient(extractor=extractor).remember(
            "the kettle whistles", topics=["kitchen"]
        )

    assert record[0].filename == __file__
    assert sent(session)["query"] == "remember@0 'the kettle whistles' topic:kitchen"


def test_extract_false_skips_a_configured_extractor(session, sent, callable_extractor):
    """``extract=False`` stores the fact under the given anchors alone."""
    extractor = callable_extractor()
    FraiseClient(extractor=extractor).remember(
        "the kettle whistles", topics=["kitchen"], extract=False
    )

    extractor.assert_not_called()
    assert sent(session)["query"] == "remember@0 'the kettle whistles' topic:kitchen"


def test_extract_true_without_extractor_raises(session):
    """Asking for extraction with nothing to extract with fails before sending."""
    with pytest.raises(FraiseError, match="no extractor"):
        FraiseClient().remember("the kettle whistles", extract=True)
    session.post.assert_not_called()


def test_extractor_object_is_called_through_its_extract_method(session, sent):
    """An Extractor is called by its named method, never through ``__call__``.

    It exposes both, and ``__call__`` delegates to ``extract``. Calling the
    named method keeps a subclass that overrides one of them honest.
    """
    extractor = MagicMock()
    extractor.extract.return_value = [Anchor(value="birds", type="topic")]
    FraiseClient(extractor=extractor).remember("the heron fishes at dawn")

    extractor.extract.assert_called_once_with("the heron fishes at dawn", Context())
    extractor.assert_not_called()
    assert sent(session)["query"] == "remember@0 'the heron fishes at dawn' topic:birds"


def test_a_message_is_read_beside_the_three_stored_before_it(session):
    """The extractor reads each message beside its graph's three latest, oldest first.

    Three back is far enough to resolve "she" or "the agency" to what a nearby
    message named. The message being read is not its own context, and the
    oldest falls out as each new one is stored.
    """
    extractor = MagicMock(return_value=[])
    del extractor.extract
    client = FraiseClient(extractor=extractor)
    for message in ["one", "two", "three", "four", "five"]:
        client.remember(message, graph=3)

    assert extractor.call_args.args == (
        "five",
        Context(recent=("two", "three", "four")),
    )


def test_the_vocabulary_is_what_extraction_filed_most_used_first(session):
    """The vocabulary holds the anchors extraction filed the graph's facts under.

    Each is spelled as the server stores it and counted once per fact. So
    "Anne" and " anne " are one entity, and an answer that names her twice
    still counts one fact. A tie keeps the order of first use. The "conv-1"
    topic given with every fact stays out. The vocabulary counts only what the
    extractor returns, and no message names it. Counted on every fact, a label
    like it would crowd out the subjects the extractor reuses.
    """
    extractor = MagicMock(
        side_effect=[
            [
                Anchor(value="adoption", type="topic"),
                Anchor(value="Anne", type="entity"),
                Anchor(value=" anne ", type="entity"),
            ],
            [
                Anchor(value="painting", type="topic"),
                Anchor(value="Anne", type="entity"),
            ],
            [Anchor(value="adoption", type="topic")],
            [],
        ]
    )
    del extractor.extract
    client = FraiseClient(extractor=extractor)
    for message in ["one", "two", "three", "four"]:
        client.remember(message, graph=1, topics=["conv-1"])

    assert extractor.call_args.args[1].vocabulary == (
        Anchor(value="adoption", type="topic"),
        Anchor(value="anne", type="entity"),
        Anchor(value="painting", type="topic"),
    )


def test_the_vocabulary_offers_the_fifty_most_used_anchors(session):
    """Past fifty anchors, the vocabulary leaves out the least used.

    Sixty topics are filed once each, then the sixtieth again. It leads, and
    the forty-nine used first fill the rest. An anchor left out is still
    counted. That is how "t59", outside the vocabulary when first filed, grew
    into it by being used again.
    """
    answers = [[Anchor(value=f"t{i}", type="topic")] for i in range(60)]
    extractor = MagicMock(
        side_effect=[*answers, [Anchor(value="t59", type="topic")], []]
    )
    del extractor.extract
    client = FraiseClient(extractor=extractor)
    for i in range(62):
        client.remember(f"message {i}", graph=4)

    assert extractor.call_args.args[1].vocabulary == tuple(
        Anchor(value=f"t{i}", type="topic") for i in [59, *range(49)]
    )


def test_a_graph_is_never_read_beside_another_graphs_messages(
    session, callable_extractor
):
    """Each graph has its own context. Nothing stored in one is read beside another's.

    One client can serve many users' graphs. A shared context would put one
    user's messages and names into the prompt that tags another's.
    """
    extractor = callable_extractor()
    client = FraiseClient(extractor=extractor)
    client.remember("Anne's flight lands at noon", graph=1)
    client.remember("the kettle whistles", graph=2)

    assert extractor.call_args.args == ("the kettle whistles", Context())


def test_a_fact_the_server_refuses_never_joins_the_context(
    session, respond, callable_extractor
):
    """Only a stored fact joins its graph's context. A refused write adds nothing.

    The context is what the graph holds. A message the server turned away has
    no place in it, and neither have the anchors extracted for it.
    """
    extractor = callable_extractor()
    client = FraiseClient(extractor=extractor)
    respond(session, {"error": "invalid query"}, status_code=400)
    with pytest.raises(FraiseAPIError):
        client.remember("the kettle whistles", graph=2)
    respond(session, {"status": "ok"})
    client.remember("the heron fishes at dawn", graph=2)

    assert extractor.call_args.args == ("the heron fishes at dawn", Context())


def test_a_fact_stored_without_extracted_anchors_still_joins_the_context(session):
    """A fact stored with extract=False, or whose extraction failed, is still read.

    It is part of the conversation the next message continues, whatever it was
    filed under. Only the vocabulary depends on what extraction found.
    """
    extractor = MagicMock(side_effect=[RuntimeError("rate limited"), []])
    del extractor.extract
    client = FraiseClient(extractor=extractor)
    client.remember("Anne: I signed the papers", graph=5, extract=False)
    with pytest.warns(FraiseWarning, match="anchor extraction failed"):
        client.remember("Mel: that is huge", graph=5)
    client.remember("Anne: she starts on Monday", graph=5)

    assert extractor.call_args.args == (
        "Anne: she starts on Monday",
        Context(recent=("Anne: I signed the papers", "Mel: that is huge")),
    )


def test_recall_never_extracts(session, callable_extractor):
    """Extraction belongs to the write path. A recall's text is never tagged."""
    extractor = callable_extractor()
    FraiseClient(extractor=extractor).recall("heron")

    extractor.assert_not_called()


def test_remember_sends_the_times_a_fact_is_given(session, query_url):
    """``said`` and ``occurred`` travel in the query, after the anchors.

    The server reads a fact's times from its remember and from nowhere else, so
    one posted string is the whole write.
    """
    FraiseClient().remember(
        "anna ran the race",
        graph=3,
        topics=["sport"],
        said=datetime(2023, 5, 8, 9, 30, tzinfo=timezone.utc),
        occurred=[date(2023, 5, 7)],
    )

    session.post.assert_called_once_with(
        query_url,
        json={
            "query": "remember@3 'anna ran the race' topic:sport "
            "said:'2023-05-08T09:30:00+00:00' occurred:'2023-05-07'"
        },
        timeout=DEFAULT_TIMEOUT_SECONDS,
    )


def test_recall_sends_its_bounds(session, query_url):
    """``since`` and ``until`` travel in the query, a when as the search it runs.

    A when is not a request of its own. It is written into the recall it
    bounds, so the server answers both in one round trip and reads the when
    from the graph of that recall.
    """
    FraiseClient().recall(
        "anna", graph=7, since=date(2023, 5, 1), until=When("regatta", clock="said")
    )

    session.post.assert_called_once_with(
        query_url,
        json={"query": "recall@7 anna since:'2023-05-01' until:(when:said regatta)"},
        timeout=DEFAULT_TIMEOUT_SECONDS,
    )


@pytest.mark.parametrize(
    "call, args, kwargs",
    [
        (FraiseClient.remember, ("anna ran the race",), {"said": "2023-05-08"}),
        (FraiseClient.remember, ("anna ran the race",), {"occurred": date(2023, 5, 7)}),
        (FraiseClient.recall, ("anna",), {"since": "7d"}),
        (FraiseClient.recall, ("anna",), {"until": When()}),
        (FraiseClient.explain, ("anna",), {"until": When("regatta", clock="heard")}),
    ],
)
def test_a_time_the_builder_refuses_never_reaches_the_wire(session, call, args, kwargs):
    """A time the builder cannot write raises before anything is posted.

    The builder refuses a time given as text, one time where ``occurred`` wants
    a sequence, and a when it cannot write, each by name. The client raises
    that error in the caller's own stack trace. Posted, the same mistake would
    come back as the server's parse error about a string the caller never saw.
    """
    with pytest.raises(FraiseQueryError):
        call(FraiseClient(), *args, **kwargs)
    session.post.assert_not_called()


def test_a_datetime_with_no_time_zone_is_sent_as_utc_and_says_so(session, sent):
    """A naive datetime is read as UTC, and the client warns at the caller's line.

    Nothing in a stored fact says which zone a naive time was meant in. A
    caller whose clock is not on UTC would file the fact hours from where they
    meant, and learn of it when a bound missed the fact. So the reading is
    named at the call that can still change it, with the value it was given.
    """
    with pytest.warns(FraiseWarning) as record:
        FraiseClient().remember("anna ran the race", said=datetime(2023, 5, 8, 9, 30))

    assert [str(warning.message) for warning in record] == [
        "datetime.datetime(2023, 5, 8, 9, 30) has no time zone, so it was read as "
        "UTC; give it a tzinfo to place it in another zone. A client reports this "
        "once, however many it is given"
    ]
    assert record[0].filename == __file__
    assert sent(session)["query"] == (
        "remember@0 'anna ran the race' said:'2023-05-08T09:30:00+00:00'"
    )


@pytest.mark.parametrize(
    "call, args, kwargs",
    [
        (
            FraiseClient.remember,
            ("anna ran the race",),
            {"occurred": [datetime(2023, 5, 7, 18, 30)]},
        ),
        (
            FraiseClient.remember,
            ("anna ran the race",),
            {
                "occurred": [
                    Interval(
                        start=datetime(2023, 5, 1, tzinfo=timezone.utc),
                        end=datetime(2023, 6, 1),
                    )
                ]
            },
        ),
        (
            FraiseClient.remember,
            ("anna ran the race",),
            {
                "said": date(2023, 5, 8),
                "occurred": (
                    date(2023, 5, 7),
                    Interval(start=datetime(2023, 5, 20), end=None),
                ),
            },
        ),
        (
            FraiseClient.remember,
            ("anna ran the race",),
            {"occurred": deque([datetime(2023, 5, 7, 18, 30)])},
        ),
        (FraiseClient.recall, ("anna",), {"since": datetime(2023, 5, 1)}),
        (FraiseClient.recall, ("anna",), {"until": datetime(2023, 5, 9)}),
        (FraiseClient.explain, ("anna",), {"since": datetime(2023, 5, 1)}),
    ],
)
def test_a_naive_datetime_is_found_wherever_a_time_is_given(
    session, call, args, kwargs
):
    """Every argument that takes a time is searched for a naive datetime.

    The builder reads one as UTC wherever it sits: in ``occurred``, at either
    edge of an interval, behind other times in the sequence, in a sequence
    that is not a list, or on a recall's bound. A place the client did not
    look would be read as UTC in silence.
    """
    with pytest.warns(FraiseWarning, match="has no time zone"):
        call(FraiseClient(), *args, **kwargs)


@pytest.mark.parametrize(
    "call, args, kwargs",
    [
        (FraiseClient.remember, ("anna ran the race",), {"said": date(2023, 5, 8)}),
        (
            FraiseClient.remember,
            ("anna ran the race",),
            {"said": datetime(2023, 5, 8, 9, 30, tzinfo=timezone.utc)},
        ),
        (
            FraiseClient.remember,
            ("anna ran the race",),
            {
                "occurred": [
                    date(2023, 5, 7),
                    Interval(
                        start=datetime(
                            2023, 5, 20, tzinfo=timezone(timedelta(hours=-7))
                        ),
                        end=None,
                    ),
                ]
            },
        ),
        (
            FraiseClient.recall,
            ("anna",),
            {
                "since": date(2023, 5, 1),
                "until": datetime(2023, 5, 9, tzinfo=timezone(timedelta(hours=2))),
            },
        ),
        (FraiseClient.recall, ("anna",), {"until": When("regatta")}),
    ],
)
def test_a_time_that_says_where_it_is_warns_about_nothing(session, call, args, kwargs):
    """A date, a datetime that carries its zone, and a when are all silent.

    A date has no clock time to place, an aware datetime says where it is, and
    a when holds no time of the caller's at all. A caller who escalates
    warnings to errors must be able to pass any of them.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        call(FraiseClient(), *args, **kwargs)


def test_a_client_warns_of_a_naive_datetime_once(session):
    """A client's first naive datetime warns, and every later one is silent.

    An ingestion loop that stamps each message with a naive time would
    otherwise print one warning per fact, all saying the same thing. One call
    that holds several warns once too. The count is the client's own, so
    another client says it again: it may be serving another caller.
    """
    client = FraiseClient()
    with pytest.warns(FraiseWarning, match="has no time zone") as record:
        client.remember(
            "anna ran the race",
            said=datetime(2023, 5, 8, 9, 30),
            occurred=[datetime(2023, 5, 7, 18, 30), datetime(2023, 5, 7, 19)],
        )
    assert len(record) == 1

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        client.remember("anna won the race", said=datetime(2023, 5, 8, 11))
        client.recall("anna", since=datetime(2023, 5, 1))

    with pytest.warns(FraiseWarning, match="has no time zone"):
        FraiseClient().recall("anna", until=datetime(2023, 5, 9))


@pytest.mark.integration
def test_client_works_as_a_context_manager(fraise_url):
    """A client built by ``with`` reaches the server inside the block."""
    with FraiseClient(fraise_url) as fraise:
        assert fraise.health() is True


@pytest.mark.integration
def test_an_injected_session_still_reaches_the_server_after_close(fraise_url):
    """Closing the client leaves a caller-supplied session usable.

    The caller owns what the caller passed in. The test uses the session after
    the client is closed, instead of inspecting a mock's close call.
    """
    session = requests.Session()
    with FraiseClient(fraise_url, session=session) as fraise:
        assert fraise.health() is True
    assert session.get(f"{fraise_url}/", timeout=10).status_code == 200
    session.close()


@pytest.mark.integration
def test_client_connects(client):
    """The client reaches the server and reads back a version string."""
    assert client.health() is True
    assert client.server_version() is not None


@pytest.mark.integration
def test_health_is_false_when_the_server_is_unreachable(dead_url):
    """health() swallows the transport error instead of raising.

    It is the probe callers use to decide whether to bother, so it has to
    answer even when nothing is listening.
    """
    assert FraiseClient(dead_url).health() is False


@pytest.mark.integration
def test_server_version_is_none_when_the_server_is_unreachable(dead_url):
    """An unreachable server reports no version rather than raising."""
    assert FraiseClient(dead_url).server_version() is None


@pytest.mark.integration
def test_explain_breaks_down_the_ranking_recall_returns(
    instrument_graph, instrument_topic, instrument_facts, client
):
    """Against the live server, explain ranks what recall ranks and says why.

    Both run one pipeline, so the same arguments reach the same facts in the
    same order. Only explain carries the breakdown. Every hit it returns was
    seen by at least one source. "cello" matches one fact, which seeds the
    recall, and the named topic admits the rest of the star, which are no
    seeds. The topic is named, so the anchor round ran and the query's block
    carries a bar for each depth. The test is read-only, since recalls write
    nothing.
    """
    kwargs = {"graph": instrument_graph, "topics": [instrument_topic], "depth": 2}
    recalled = client.recall("cello", **kwargs)
    explained = client.explain("cello", **kwargs)

    assert [hit.value for hit in explained.hits] == [hit.value for hit in recalled.hits]
    assert all(hit.explain is None for hit in recalled.hits)
    assert recalled.explain is None

    blocks = {hit.value: hit.explain for hit in explained.hits}
    assert all(block and block.contributions for block in blocks.values())
    assert {value for value, block in blocks.items() if block and block.seed} == {
        instrument_facts["cello"]
    }
    assert explained.explain is not None
    assert explained.explain.terms == ["cello"]
    assert explained.explain.seeds["text"] == 1
    assert set(explained.explain.admission) == {1, 2}
    assert set(explained.explain.timings) == {"text", "vector", "anchor", "graph"}


@pytest.mark.integration
def test_explain_shows_the_fact_a_when_bound_was_read_from(
    client, timeline_graph, timeline_word, timeline_facts
):
    """An explained recall bounded by a when carries what the when answered.

    ``until=When("noonmark")`` keeps what happened before the race, so both
    recalls find the caulking alone. Only the explained one says where the
    bound came from: under ``until``, the when's own result, the race it read
    with the day it happened on, which is also the time the result answers
    with and the bound was cut at. The when is explained with the recall, so
    its hit and its result carry blocks of their own, and its block lists the
    term it searched.
    """
    kwargs = {"graph": timeline_graph, "until": When("noonmark")}
    recalled = client.recall(timeline_word, **kwargs)
    explained = client.explain(timeline_word, **kwargs)

    assert [hit.value for hit in explained.hits] == [timeline_facts["dawnmark"]]
    assert [hit.value for hit in recalled.hits] == [timeline_facts["dawnmark"]]
    assert recalled.explain is None
    assert explained.explain is not None
    assert set(explained.explain.when) == {"until"}

    bound = explained.explain.when["until"]
    [read] = bound.hits
    assert read.value == timeline_facts["noonmark"]
    assert read.occurred == [
        Interval(
            start=datetime(2023, 5, 7, tzinfo=timezone.utc),
            end=datetime(2023, 5, 8, tzinfo=timezone.utc),
        )
    ]
    assert read.explain is not None
    assert read.explain.seed is True
    assert (bound.start, bound.end) == (
        datetime(2023, 5, 7, tzinfo=timezone.utc),
        datetime(2023, 5, 8, tzinfo=timezone.utc),
    )
    assert bound.explain is not None
    assert bound.explain.terms == ["noonmark"]
    assert bound.explain.when == {}


@pytest.mark.integration
def test_a_describe_of_the_whole_graph_counts_every_fact_and_anchor(
    client, stats_graph
):
    """A describe of a graph alone counts all of it, exactly, anchors most filed first.

    The stats graph is claimed, so its counts are exact. Three facts: two filed
    under topic:birds and entity:heron, one of those under entity:egret too,
    and one filed under nothing, still counted. None was given a time, so each
    reads the moment it was written on every clock, and the three spans are
    the same span.
    """
    catalogue = client.describe(graph=stats_graph)

    assert (catalogue.graph, catalogue.scope) == (stats_graph, "")
    assert (catalogue.facts, catalogue.anchors) == (3, 3)
    assert [(e.value, e.facts) for e in catalogue.topics] == [("birds", 2)]
    assert [(e.value, e.facts) for e in catalogue.entities] == [
        ("heron", 2),
        ("egret", 1),
    ]
    assert catalogue.written is not None
    assert catalogue.happened == catalogue.said == catalogue.written
    assert catalogue.empty is False
    assert catalogue.warnings == []


@pytest.mark.integration
def test_a_describe_of_one_entity_counts_the_facts_each_anchor_shares_with_it(
    client, stats_graph
):
    """Under an entity alone, every anchor beside it counts the facts they share.

    The heron files two facts in the graph, but only one of them is the
    egret's, so beside the egret it counts one: its own count is read from a
    describe of the heron. The egret and the heron tie, so they are listed by
    value.
    """
    catalogue = client.describe(graph=stats_graph, entities=["egret"])

    assert catalogue.scope == "entity:egret"
    assert (catalogue.facts, catalogue.anchors) == (1, 3)
    assert [(e.value, e.facts) for e in catalogue.topics] == [("birds", 1)]
    assert [(e.value, e.facts) for e in catalogue.entities] == [
        ("egret", 1),
        ("heron", 1),
    ]


@pytest.mark.integration
def test_top_caps_the_anchors_a_describe_lists_never_what_it_counts(
    client, stats_graph
):
    """``top`` caps the topics and the entities listed, and nothing it counts.

    Under describe ``top`` is how many anchors of each kind to list. The facts
    and the anchors are still counted in full, so a caller knows how much the
    list left out.
    """
    catalogue = client.describe(graph=stats_graph, top=1)

    assert catalogue.scope == "top:1"
    assert (catalogue.facts, catalogue.anchors) == (3, 3)
    assert [e.value for e in catalogue.topics] == ["birds"]
    assert [e.value for e in catalogue.entities] == ["heron"]


@pytest.mark.parametrize(
    "kwargs, facts, happened, said",
    [
        (
            {},
            3,
            Interval(
                start=datetime(2023, 5, 3, tzinfo=timezone.utc),
                end=datetime(2023, 5, 11, tzinfo=timezone.utc),
            ),
            Interval(
                start=datetime(2023, 5, 6, tzinfo=timezone.utc),
                end=datetime(2023, 5, 20, 0, 0, 0, 1, tzinfo=timezone.utc),
            ),
        ),
        (
            {"since": date(2023, 5, 5)},
            2,
            Interval(
                start=datetime(2023, 5, 7, tzinfo=timezone.utc),
                end=datetime(2023, 5, 11, tzinfo=timezone.utc),
            ),
            Interval(
                start=datetime(2023, 5, 6, tzinfo=timezone.utc),
                end=datetime(2023, 5, 8, 0, 0, 0, 1, tzinfo=timezone.utc),
            ),
        ),
        (
            {"until": When("noonmark")},
            1,
            Interval(
                start=datetime(2023, 5, 3, tzinfo=timezone.utc),
                end=datetime(2023, 5, 4, tzinfo=timezone.utc),
            ),
            Interval(
                start=datetime(2023, 5, 20, tzinfo=timezone.utc),
                end=datetime(2023, 5, 20, tzinfo=timezone.utc),
            ),
        ),
    ],
)
@pytest.mark.integration
def test_a_describe_of_a_search_spans_the_times_its_facts_hold(
    kwargs, facts, happened, said, client, timeline_graph, timeline_word
):
    """A describe's spans run from the earliest of its facts' times to the latest.

    The timeline happened on 3, 7 and 10 May, each a whole day, and was said on
    20, 8 and 6 May, each a moment, so the two clocks order it differently: the
    happened span ends where the mooring's day does, and the said span a
    microsecond past the moment the caulking was reported: an ``Interval``
    excludes its end, so a span of several moments ends just past the last to
    hold it. A single moment stays that moment. A bound keeps the facts a
    recall would keep, and the spans cover those alone. The facts are filed
    under nothing, so no anchor is listed.
    """
    catalogue = client.describe(timeline_word, graph=timeline_graph, **kwargs)

    assert (catalogue.facts, catalogue.anchors) == (facts, 0)
    assert catalogue.happened == happened
    assert catalogue.said == said
    assert (catalogue.topics, catalogue.entities) == ([], [])


@pytest.mark.integration
def test_a_describe_that_reached_nothing_on_a_populated_graph_is_not_empty(
    client, stats_graph, no_match
):
    """A describe that matched nothing counts nothing, and the graph is not empty.

    The graph holds facts, so the search is what to change, and ``empty`` is
    False. No fact was reached, so no span is set and the catalogue is false.
    """
    catalogue = client.describe(no_match, graph=stats_graph)

    assert catalogue.empty is False
    assert (catalogue.facts, catalogue.anchors) == (0, 0)
    assert catalogue.happened is None
    assert bool(catalogue) is False


@pytest.mark.integration
def test_a_describe_of_an_empty_graph_says_the_graph_is_empty(client, empty_graph):
    """A describe of a graph nothing was ever written to sets ``empty``.

    The server answers 204, as for any read of that graph. The catalogue still
    names the graph, so a caller learns which graph holds nothing, not just
    that something did.
    """
    catalogue = client.describe(graph=empty_graph)

    assert catalogue.empty is True
    assert (catalogue.graph, catalogue.facts) == (empty_graph, 0)
    assert bool(catalogue) is False


@pytest.mark.integration
def test_check_compatibility_accepts_the_live_server(client):
    """The running server falls inside SUPPORTED_SERVER, silently.

    SUPPORTED_SERVER is a hardcoded range, so this fails the day the image
    moves outside it.
    """
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert client.check_compatibility() is True
    assert caught == []


@pytest.mark.integration
def test_check_compatibility_strict_does_not_raise(client):
    """Strict mode passes against a supported server instead of raising."""
    assert client.check_compatibility(strict=True) is True


@pytest.mark.integration
def test_stats_counts_what_was_remembered(client, stats_graph):
    """The stats graph's row counts exactly the facts, anchors and vector written.

    The graph is claimed for this test alone, so its counts are exact, not
    lower bounds. Three facts, one topic and two entities make six vertices.
    There are five fact-to-anchor edges and eleven nodes. A forest with nothing
    to compact holds the one vector as one entry. The daemon's config leaves
    the relevance model at its default, so the text index ranks with BM25.
    Every other row is at its own id.
    """
    stats = client.stats()

    assert [row.id for row in stats] == list(range(len(stats)))
    assert stats[stats_graph] == GraphStats(
        id=stats_graph,
        vertices=6,
        edges=5,
        nodes=11,
        vectors=1,
        forest_entries=1,
        relevance="bm25",
    )


@pytest.mark.integration
def test_remember_then_recall_returns_the_fact(client, round_trip_graph):
    """A fact stored through the SDK is found through the SDK."""
    client.remember("the kettle whistles when the water boils", graph=round_trip_graph)
    result = client.recall("kettle", graph=round_trip_graph)
    assert "the kettle whistles when the water boils" in [h.value for h in result]


@pytest.mark.integration
def test_a_fact_is_found_under_the_anchors_extracted_for_it(
    fraise_url, round_trip_graph, callable_extractor
):
    """A fact the extractor tagged is recalled by those anchors, verbatim.

    No anchors were given, so all of them are the extractor's. A recall by the
    topic, or by the multi-word entity, returns the fact exactly as written.
    """
    fact = "Anne's flight lands at Lisbon airport at noon"
    with FraiseClient(fraise_url, extractor=callable_extractor()) as client:
        client.remember(fact, graph=round_trip_graph)
        by_topic = client.recall(graph=round_trip_graph, topics=["trips"])
        by_entity = client.recall(graph=round_trip_graph, entities=["lisbon airport"])

    assert fact in [hit.value for hit in by_topic]
    assert fact in [hit.value for hit in by_entity]


@pytest.mark.integration
def test_a_failed_extraction_still_stores_the_fact(fraise_url, round_trip_graph):
    """An extractor that fails costs the anchors, but the fact is still stored.

    It is found by its own words afterwards. A failed extraction never loses
    the message it was reading.
    """
    extractor = MagicMock(side_effect=RuntimeError("rate limited"))
    del extractor.extract
    fact = "the lighthouse keeper logs every passing ship"
    with FraiseClient(fraise_url, extractor=extractor) as client:
        with pytest.warns(FraiseWarning, match="anchor extraction failed"):
            client.remember(fact, graph=round_trip_graph)
        result = client.recall("lighthouse", graph=round_trip_graph)

    assert fact in [hit.value for hit in result]


@pytest.mark.integration
def test_a_lone_seed_hub_stays_silent(instrument_graph, door_topic, client):
    """A single seed's topic hub stays silent in either graph lane.

    The hub holds exactly its fair share, so it transmits nothing and its
    siblings never surface. This is hub silence through the SDK. An anchor the
    seeds discover is heard only when its members matched better than its size
    predicts. The recall names the door, because the anchor round runs only
    beside an anchor the recall names, and a named hub owes no fair share.
    depth=1 admits an anchor only well above its fair share, and depth=2 any
    anchor above it. The hub clears neither bar.
    """
    for depth in (1, 2):
        hits = client.recall(
            "cello", graph=instrument_graph, topics=[door_topic], depth=depth
        )
        assert hits.count == 1, f"depth={depth}: a fair-share hub must not transmit"


@pytest.mark.integration
def test_top_caps_the_number_of_results(instrument_graph, instrument_facts, client):
    """``top`` truncates a recall that would otherwise return every match.

    Each fact matches its own instrument keyword, so seeding with all four
    matches every fact. The facts also share "the" and "is". Those are stop
    words, stripped at index time, so no single common term matches them all.
    """
    capped = client.recall(*instrument_facts, graph=instrument_graph, top=2)
    assert capped.count == 2
    assert client.recall(
        *instrument_facts, graph=instrument_graph, top=10
    ).count == len(instrument_facts)


@pytest.mark.integration
def test_a_topic_beside_a_keyword_lifts_the_facts_under_it(
    instrument_graph, instrument_topic, instrument_facts, client
):
    """A named topic beside a keyword filters nothing and lifts its facts.

    The cello fact comes first on its own match. The named topic owes no fair
    share, so it passes that match's mass to every other instrument filed under
    it, and they follow.
    """
    lifted = client.recall(
        "cello", graph=instrument_graph, topics=[instrument_topic], depth=2
    )
    assert lifted.hits[0].value == instrument_facts["cello"]
    assert lifted.count == len(instrument_facts)


@pytest.mark.integration
def test_recall_is_reachable_with_an_anchor_and_no_keyword(
    instrument_graph, instrument_topic, client
):
    """``client.recall(topics=[...])`` passes the parser and reaches the server.

    This is "everything about X". An anchor seeds a recall on its own, so a
    caller need not pad it with a keyword they do not mean. The count is not
    asserted. The test pins that the question can be asked, not what it
    returns.
    """
    result = client.recall(graph=instrument_graph, topics=[instrument_topic])
    assert result.count >= 0


@pytest.mark.parametrize("words", [["kettle", "top"], ["since", "7d"], ["Top"]])
@pytest.mark.integration
def test_a_keyword_spelled_search_word_is_not_a_clause(words, client, round_trip_graph):
    """A search word that spells a keyword is a word, wherever it is passed.

    The server reads a bare reserved word as syntax, in any position and any
    casing. Built bare, ``recall("since", "7d")`` would be a 400 asking whether
    ``since:7d`` was meant. The builder quotes the word and warns. So the
    position and casing of a word do not decide whether the query parses, and
    the warning still names the other reading. The test is read-only, since
    recalls write nothing.
    """
    with pytest.warns(FraiseWarning, match="is a reserved word"):
        result = client.recall(*words, graph=round_trip_graph)
    assert result.count >= 0


@pytest.mark.integration
def test_recall_without_a_match_is_empty(client, round_trip_graph, no_match):
    """A keyword no fact contains yields an empty, falsey result."""
    result = client.recall(no_match, graph=round_trip_graph)
    assert result.count == 0
    assert bool(result) is False


@pytest.mark.integration
def test_an_unambiguous_recall_carries_no_warnings(client, round_trip_graph, no_match):
    """A recall with nothing keyword-shaped in it warns about nothing.

    The list is empty and no FraiseWarning is emitted. Callers who escalate
    warnings to errors pass clean queries untouched.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("error", FraiseWarning)
        result = client.recall(no_match, graph=round_trip_graph)

    assert result.warnings == []


@pytest.mark.parametrize(
    "kwargs, kept",
    [
        ({}, ["dawnmark", "noonmark", "duskmark"]),
        ({"since": date(2023, 5, 5)}, ["noonmark", "duskmark"]),
        ({"until": date(2023, 5, 8)}, ["dawnmark", "noonmark"]),
        ({"since": date(2023, 5, 5), "until": date(2023, 5, 8)}, ["noonmark"]),
        ({"until": date(2023, 5, 7)}, ["dawnmark"]),
        (
            {"since": datetime(2023, 5, 7, 12, tzinfo=timezone.utc)},
            ["noonmark", "duskmark"],
        ),
        ({"until": When("noonmark")}, ["dawnmark"]),
        ({"since": When("noonmark")}, ["duskmark"]),
        ({"until": When("noonmark", clock="said")}, ["duskmark"]),
        ({"since": When("noonmark", clock="said")}, ["dawnmark", "noonmark"]),
        ({"since": When("noonmark", clock="written")}, ["noonmark", "duskmark"]),
        ({"since": When("dawnmark"), "until": When("duskmark")}, ["noonmark"]),
    ],
)
@pytest.mark.integration
def test_a_bound_keeps_the_facts_inside_its_window(
    kwargs, kept, client, timeline_graph, timeline_word, timeline_facts
):
    """``since`` and ``until`` keep the facts whose time falls inside the window.

    The timeline happened dawn, noon, dusk, on 3, 7 and 10 May, and was said
    dusk, noon, dawn, on 6, 8 and 20 May. A date or a datetime bounds when a
    fact happened. A window holds its start and stops short of its end: the
    race, which fills the 7th, is out of ``until`` the 7th and in ``until`` the
    8th, and a ``since`` at noon on the 7th still finds it.

    A when bounds on the clock it names. ``until`` reads where its answer
    starts and ``since`` where it ends, so the race is in neither window of
    ``When("noonmark")``. Asked when it was said, the same when splits the
    timeline the other way: only the mooring was said before the race was. A
    moment is its own start and end, so ``since`` a said or written time keeps
    the fact the when found.
    """
    result = client.recall(timeline_word, graph=timeline_graph, **kwargs)

    assert sorted(hit.value for hit in result) == sorted(
        timeline_facts[word] for word in kept
    )


@pytest.mark.integration
def test_a_when_no_fact_answers_returns_nothing_and_says_why(
    client, timeline_graph, timeline_word, no_match
):
    """A when that finds no fact leaves the recall no bound, and the result says so.

    The recall returns nothing. Run without the bound, it would answer a
    question the caller did not ask, with hits from any time. The warning is
    what tells this apart from a bound that kept no fact.
    """
    with pytest.warns(FraiseWarning, match="the when matched no fact"):
        result = client.recall(
            timeline_word, graph=timeline_graph, until=When(no_match)
        )

    assert result.count == 0
    assert result.warnings == [
        "until: the when matched no fact, so it has no time to answer with; "
        "the recall has no bound to read and returns no hits"
    ]


@pytest.mark.integration
def test_a_day_given_as_a_date_comes_back_as_that_day_in_utc(
    client, timeline_graph, timeline_facts
):
    """A ``date`` is read in UTC: the whole day it happened, the midnight it was said.

    ``occurred`` holds spans, so the day comes back from its midnight to the
    next. ``said`` is one moment, so the day comes back as its first.
    """
    result = client.recall("noonmark", graph=timeline_graph)

    [hit] = [hit for hit in result.hits if hit.value == timeline_facts["noonmark"]]
    assert hit.said == datetime(2023, 5, 8, tzinfo=timezone.utc)
    assert hit.occurred == [
        Interval(
            start=datetime(2023, 5, 7, tzinfo=timezone.utc),
            end=datetime(2023, 5, 8, tzinfo=timezone.utc),
        )
    ]


@pytest.mark.integration
def test_a_naive_datetime_is_stored_as_utc(fraise_url, round_trip_graph):
    """A datetime with no time zone lands on the server as that clock time in UTC.

    The unit tests pin what the client sends and that it warns. This pins what
    the warning says happened. The test builds its own client, because the
    session's shared one may already have given its one warning.
    """
    fact = "the purser rang the naiveprobe bell"
    with FraiseClient(fraise_url) as fraise:
        with pytest.warns(FraiseWarning, match="has no time zone"):
            fraise.remember(
                fact, graph=round_trip_graph, said=datetime(2023, 5, 8, 9, 30)
            )
        result = fraise.recall("naiveprobe", graph=round_trip_graph)

    [hit] = [hit for hit in result.hits if hit.value == fact]
    assert hit.said == datetime(2023, 5, 8, 9, 30, tzinfo=timezone.utc)


@pytest.mark.integration
def test_a_configured_embedder_stores_and_finds_a_fact_by_vector(
    vector_graph, embedding_client
):
    """The implicit-vector path end to end.

    ``remember`` encodes the value, ``recall`` encodes the query phrase, and
    the server matches the two.
    """
    fact = "the barometer falls before a storm"
    embedding_client.remember(fact, graph=vector_graph)
    result = embedding_client.recall("barometer", graph=vector_graph, query=fact)
    assert fact in [h.value for h in result]


@pytest.mark.integration
def test_a_when_finds_a_fact_worded_differently_by_its_vector(
    embedding_client,
    vector_timeline_graph,
    timeline_word,
    timeline_facts,
    race_paraphrase,
):
    """A when worded as no fact is still answered, by the vector it is sent with.

    The race was stored with the vector of words it does not hold, as an
    embedder that read the two wordings alike would have stored it. So the
    when's words match nothing, and only its vector can find the race. The
    recall keeps what happened before the race began: the caulking.
    """
    result = embedding_client.recall(
        timeline_word,
        graph=vector_timeline_graph,
        until=When(query=race_paraphrase),
    )

    assert [hit.value for hit in result] == [timeline_facts["dawnmark"]]


@pytest.mark.integration
def test_a_when_sent_without_its_vector_matches_by_its_words_alone(
    embedding_client, vector_timeline_graph, timeline_word, race_paraphrase
):
    """With ``embed=False`` the same when matches no fact, and the recall says so.

    This is the control for the test above: the words alone do not find the
    race, so the vector is what did.
    """
    with pytest.warns(FraiseWarning, match="the when matched no fact"):
        result = embedding_client.recall(
            timeline_word,
            graph=vector_timeline_graph,
            until=When(query=race_paraphrase),
            embed=False,
        )

    assert result.count == 0


@pytest.mark.integration
def test_an_explicit_vector_overrides_the_embedder(
    vector_graph, vector_dim, embedding_client
):
    """An explicit ``vector`` is what reaches the server, not the embedder's.

    The test passes a vector of the wrong width, and the server refuses it. Had
    the client encoded the value instead, the vector would have had the graph's
    width and the write would have succeeded. So the failure proves the
    override.
    """
    with pytest.raises(FraiseAPIError):
        embedding_client.remember(
            "the sundial needs no winding",
            graph=vector_graph,
            vector=[0.5] * (vector_dim // 2),
        )


@pytest.mark.integration
def test_embed_false_stores_a_fact_without_a_vector(
    vector_graph, client, recalled_values
):
    """Opting out of embedding still produces a valid write.

    The fact is read back through the plain client, so the check is a pure
    keyword recall. An embedding client would also reach every other fact in
    the graph by vector.
    """
    fact = "the hourglass measures three minutes"
    client.remember(fact, graph=vector_graph, embed=False)
    assert fact in recalled_values("hourglass", vector_graph)


@pytest.mark.integration
def test_a_mismatched_vector_dimension_is_rejected(vector_graph, vector_dim, client):
    """A wrong-width vector is a 400 naming the expected and supplied dimensions.

    It is a client error the caller can correct, not a server fault to retry.
    """
    with pytest.raises(FraiseAPIError) as excinfo:
        client.remember(
            "a vector of the wrong width",
            graph=vector_graph,
            vector=[0.5] * (vector_dim // 2),
        )
    assert excinfo.value.status_code == 400
    assert f"expects {vector_dim}, got {vector_dim // 2}" in excinfo.value.message


@pytest.mark.integration
def test_query_returns_the_decoded_body(client, instrument_graph, no_match):
    """The raw escape hatch returns the server's decoded JSON body.

    The test asks for the populated graph, not the bare id. A recall of a graph
    that holds nothing is answered 204 with no body. On an unpopulated graph,
    this would assert against ``{}``.
    """
    body = client.query(f"recall@{instrument_graph} {no_match}")
    assert body["results"] == {"count": 0, "hits": []}


@pytest.mark.integration
def test_query_returns_the_write_acknowledgement(client, round_trip_graph):
    """A write answers with its own shape, not a recall's empty envelope.

    This is a wire contract, so it is pinned against the live server.
    ``{"status": "ok"}`` tells a stored fact from a search that found nothing.
    """
    body = client.query(
        f"remember@{round_trip_graph} 'the acknowledgement is its own shape'"
    )

    assert body == {"status": "ok"}


@pytest.mark.integration
def test_recall_of_an_empty_graph_says_the_graph_is_empty(client, empty_graph):
    """A recall of a graph nothing was ever written to sets ``empty``.

    The server carries this in the status line (204), and it survives into the
    result. Without it, the caller sees the same empty result as a query that
    missed. They would debug the query when they should check whether they
    ever wrote.
    """
    result = client.recall("zebras", graph=empty_graph)

    assert result.empty is True
    assert result.count == 0
    assert list(result) == []


@pytest.mark.integration
def test_recall_that_missed_on_a_populated_graph_is_not_empty(
    client, instrument_graph, no_match
):
    """The other half of the pair, against the live server.

    The result set is just as empty, but ``empty`` is False. The graph holds
    facts, and the keyword matched none of them.
    """
    result = client.recall(no_match, graph=instrument_graph)

    assert result.empty is False
    assert result.count == 0


@pytest.mark.integration
def test_query_surfaces_a_server_error_as_an_api_error(client):
    """A rejected query becomes FraiseAPIError carrying the server's message.

    The error envelope the client unpacks is the server's, not a fixture's, so
    this fails if the server stops reporting failures as ``{"error": ...}``.
    """
    with pytest.raises(FraiseAPIError) as excinfo:
        client.query("this is not a query")
    assert excinfo.value.status_code == 400
    assert "parse error" in excinfo.value.message


@pytest.mark.integration
def test_an_unreachable_server_raises_fraise_error(dead_url, round_trip_graph):
    """A transport failure arrives as FraiseError, not a requests exception.

    A refused connection reaches that branch every time. A timeout would race a
    local server that answers faster than the clock.
    """
    with pytest.raises(FraiseError, match="could not reach fraise"):
        FraiseClient(dead_url).query(f"recall@{round_trip_graph} anything")
