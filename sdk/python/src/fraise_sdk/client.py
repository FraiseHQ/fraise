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

"""Synchronous HTTP client for a Fraise server."""

from __future__ import annotations

import functools
import sys
import time
import warnings
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Sequence
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime

import requests

from fraise_sdk import query as _query
from fraise_sdk.compat import warn
from fraise_sdk.constants import (
    DEFAULT_BACKOFF_SECONDS,
    DEFAULT_BASE_URL,
    DEFAULT_RETRIES,
    DEFAULT_TIMEOUT_SECONDS,
    MAX_BACKOFF_SECONDS,
    MAX_RECENT,
    MAX_VOCABULARY,
    NO_CONTENT,
    QUERY_PATH,
    RETRY_STATUSES,
    SDK_FILES,
    SERVER_MAX_EXCLUSIVE,
    SERVER_MIN,
    STATS_PATH,
    SUPPORTED_SERVER,
)
from fraise_sdk.errors import FraiseAPIError, FraiseError, FraiseWarning
from fraise_sdk.models import Catalogue, GraphStats, Interval, RecallResult
from fraise_sdk.providers.base import (
    Anchor,
    Context,
    Embedder,
    EmbedderLike,
    Extractor,
    ExtractorLike,
    resolve_embedder,
    resolve_extractor,
)
from fraise_sdk.query import When


def _with_extracted(
    given: Sequence[str] | None, extracted: Sequence[str]
) -> Sequence[str] | None:
    """Return ``given`` plus the extracted values it does not already hold.

    The server lowercases anchors, so values that differ only in case are
    repeats. A bare string is returned as is, so the builder can reject it by
    name.
    """
    if not extracted or isinstance(given, str):
        return given
    merged = list(given or [])
    seen = {value.strip().lower() for value in merged}
    for value in extracted:
        key = value.strip().lower()
        if key and key not in seen:
            seen.add(key)
            merged.append(value.strip())
    return merged


def _parse_version(text: str) -> tuple[int, int, int] | None:
    """Parse ``major.minor.patch`` into a tuple, ignoring any pre-release suffix.

    Returns ``None`` when the string is not a recognisable version.
    """
    parts = text.strip().lstrip("v").split(".")
    if len(parts) < 3:
        return None
    out: list[int] = []
    for part in parts[:3]:
        digits = ""
        for char in part:
            if not char.isdigit():
                break
            digits += char
        if not digits:
            return None
        out.append(int(digits))
    return (out[0], out[1], out[2])


def _retry_after(value: str | None) -> float | None:
    """Return the seconds a ``Retry-After`` header asks the client to wait.

    The header is a number of seconds or an HTTP date, and a date already past
    asks for no wait. Returns ``None`` when the header is absent or reads as
    neither, so the client's own backoff applies.
    """
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    # An HTTP date is in GMT. One written with a -0000 zone parses with none,
    # and is read in GMT too.
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


class FraiseClient:
    """A thin, synchronous client over the Fraise query API.

    Memory operations go through ``POST /api/v1/q``. :meth:`remember` and
    :meth:`recall` are typed conveniences over it. :meth:`query` is the escape
    hatch for raw query strings. :meth:`explain` sends the recall
    :meth:`recall` would send behind the ``explain`` prefix, which breaks down
    every hit's score and the search behind it. :meth:`describe` sends it with
    ``describe`` in front, for the shape of what it reaches instead of the
    facts. :meth:`stats` reads
    ``GET /api/v1/stats`` for how much each graph holds.

    Requests go through one :class:`requests.Session` for connection reuse. The
    client creates it unless ``session`` passes one in. Use the client as a
    context manager (``with FraiseClient() as f: ...``) or call :meth:`close`
    to close a session it created. A passed-in session is left open.

    A request the server sheds is sent again, up to ``retries`` times: a 429,
    when the queue it waits on stayed full, and a 503, when the server is
    shutting down. The server answers both before it queues the query, so
    the query has not run, and a write is retried as a read is: sending it
    again cannot store a fact twice. The first retry waits ``backoff``
    seconds, each later one twice as long as the one before, and none longer
    than 30 seconds. A ``Retry-After`` the response carries sets the wait
    instead, and one asking for longer than 30 seconds ends the retries. A
    request still shed when they run out raises :class:`FraiseAPIError` with
    the last answer. ``retries=0`` turns retrying off.

    Pass ``embedder`` to have :meth:`remember` and :meth:`recall` encode their
    text into a vector automatically. It is an object with an ``embed(text)``
    method, or a plain ``callable(text) -> Sequence[float]``. Without one, both
    work on text alone. Any call can still pass an explicit ``vector`` or opt
    out with ``embed=False``.

    Pass ``extractor`` to have :meth:`remember` file each fact under the topics
    and entities it finds in the text, beside any given ones. It is an object
    with an ``extract(text, context)`` method, or a plain
    ``callable(text, context) -> Sequence[Anchor]``. The text itself is stored
    verbatim. ``extract=False`` opts a call out. Each message is read in its
    graph's :class:`~fraise_sdk.providers.base.Context`: the latest facts
    stored in that graph, and the anchors extraction filed them under. The
    client keeps one context per graph, in this process only. A new client
    starts every graph's context empty.
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        retries: int = DEFAULT_RETRIES,
        backoff: float = DEFAULT_BACKOFF_SECONDS,
        session: requests.Session | None = None,
        embedder: Embedder | EmbedderLike | None = None,
        extractor: Extractor | ExtractorLike | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self._owns_session = session is None
        self._session = session or requests.Session()
        self._embed_fn = resolve_embedder(embedder)
        self._extract_fn = resolve_extractor(extractor)
        # Each graph's context, built from the facts this client stored there:
        # the latest values, and how many facts carry each extracted anchor.
        # All counts are kept, not just the top ones, so an anchor outside the
        # vocabulary's cap can still grow into it.
        self._recent: defaultdict[int, deque[str]] = defaultdict(
            lambda: deque(maxlen=MAX_RECENT)
        )
        self._vocabulary: defaultdict[int, Counter[Anchor]] = defaultdict(Counter)
        # Whether this client has already warned about a datetime with no time
        # zone. A loop that stores a conversation passes one per message, and
        # the reading is the same for all of them, so it is said once.
        self._warned_naive = False

    def close(self) -> None:
        """Close the session the client created. A passed-in session stays open."""
        if self._owns_session:
            self._session.close()

    def __enter__(self) -> FraiseClient:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def health(self) -> bool:
        """Return whether the server's health endpoint answers 200. Never raises."""
        try:
            response = self._session.get(f"{self.base_url}/", timeout=self.timeout)
        except requests.RequestException:
            return False
        return response.status_code == 200

    def server_version(self) -> str | None:
        """Return the server's reported version, or ``None`` if unavailable.

        Reads the ``version`` field from the health endpoint. ``None`` means the
        server is unreachable, answered non-200, or predates version reporting.
        """
        try:
            response = self._session.get(f"{self.base_url}/", timeout=self.timeout)
        except requests.RequestException:
            return None
        if response.status_code != 200:
            return None
        try:
            body = response.json()
        except ValueError:
            return None
        version = body.get("version") if isinstance(body, dict) else None
        return version if isinstance(version, str) and version else None

    def check_compatibility(self, *, strict: bool = False) -> bool:
        """Check that the server's version is within :data:`SUPPORTED_SERVER`.

        It makes one health request, and only when called.

        Args:
            strict: raise instead of warning when the version is out of range
                or cannot be read.

        Returns:
            ``True`` if the version is in range. Otherwise a :class:`UserWarning`
            is emitted and ``False`` returned.

        Raises:
            FraiseError: in strict mode, if the version is out of range or
                cannot be read.
        """
        version = self.server_version()
        if version is None:
            message = f"could not determine fraise server version at {self.base_url}"
            if strict:
                raise FraiseError(message)
            warnings.warn(message, stacklevel=2)
            return False

        parsed = _parse_version(version)
        if parsed is None or not (SERVER_MIN <= parsed < SERVER_MAX_EXCLUSIVE):
            message = (
                f"fraise server {version} is outside this SDK's supported range "
                f"{SUPPORTED_SERVER}; behaviour may be undefined"
            )
            if strict:
                raise FraiseError(message)
            warnings.warn(message, stacklevel=2)
            return False
        return True

    def stats(self, *, timeout: float | None = None) -> list[GraphStats]:
        """Return how much each graph holds, one row per graph, in id order.

        It reads ``GET /api/v1/stats``, which the server computes from the live
        graphs on every call. Every allocated graph has a row, empty ones
        included. So the list's length is the server's graph count, and a
        graph's row sits at its id.

        Unlike :meth:`health`, it raises on failure instead of returning a
        value. It raises :class:`FraiseError` on a timeout or an unreachable
        server, and :class:`FraiseAPIError` on any non-2xx response. A caller
        checking a restore or sizing a run must not mistake an unreachable
        server for an empty one.

        Args:
            timeout: per-call override of the client's timeout.

        Returns:
            One :class:`~fraise_sdk.models.GraphStats` per graph.
        """
        _, body = self._request(self._session.get, STATS_PATH, timeout=timeout)
        return [GraphStats.from_json(row) for row in body.get("graphs") or []]

    def remember(
        self,
        value: str,
        *,
        graph: int = 0,
        topics: Sequence[str] | None = None,
        entities: Sequence[str] | None = None,
        said: date | datetime | None = None,
        occurred: Sequence[date | datetime | Interval] | None = None,
        vector: Sequence[float] | None = None,
        embed: bool | None = None,
        extract: bool | None = None,
        timeout: float | None = None,
    ) -> None:
        """Store ``value`` as a fact in ``graph``.

        ``topics`` and ``entities`` are the anchors the fact is filed under.
        Facts that share an anchor can reach one another on recall.

        ``said`` is when the fact was said, such as the date of the message it
        comes from. ``occurred`` holds each span over which what it states
        happened: a ``date`` for a whole day, a ``datetime`` for one moment, or
        an :class:`~fraise_sdk.models.Interval` between two moments. A fact
        given no ``occurred`` happened when it was said, and one given no
        ``said`` was said when the server wrote it. A fact remembered again
        takes the times of the later call. A datetime with no time zone is
        read as UTC, and the client says so once, in a :class:`FraiseWarning`.

        If the client has an extractor, the fact is also filed under the
        anchors it finds in ``value``, after the given ``topics`` and
        ``entities``. ``value`` itself is stored verbatim. ``extract``
        overrides that default per call. ``True`` forces extraction, and errors
        if no extractor is set. ``False`` skips it. A failed extraction costs
        the extracted anchors, never the fact. The fact is stored under the
        given anchors, and a :class:`FraiseWarning` names the failure.

        The extractor reads ``value`` in ``graph``'s context. Once the server
        has stored the fact, the fact joins that context, extracted or not. The
        context's vocabulary counts only the anchors the extractor returned.

        A vector is attached when one is available. An explicit ``vector``
        always wins. Otherwise, if the client has an embedder, ``value`` is
        encoded automatically. ``embed`` overrides that default per call.
        ``True`` forces encoding, and errors if no embedder is set. ``False``
        skips it. The first vector written to a graph fixes that graph's
        dimension. Later writes must match it.

        Returns nothing on success and raises :class:`FraiseAPIError` if the
        server rejects the write.
        """
        topics, entities, found = self._resolve_anchors(
            value, graph, topics, entities, extract
        )
        resolved = self._resolve_vector(vector, value, embed)
        text = _query.build_remember(
            value,
            graph=graph,
            topics=topics,
            entities=entities,
            said=said,
            occurred=occurred,
            with_vector=resolved is not None,
        )
        self._warn_naive(said, *(occurred or ()))
        parameters = {_query.VECTOR_PARAM: resolved} if resolved is not None else None
        self._post(text, parameters=parameters, timeout=timeout)
        if self._extract_fn is not None:
            self._learn(graph, value, found)

    def recall(
        self,
        *keywords: str,
        graph: int = 0,
        query: str | None = None,
        topics: Sequence[str] | None = None,
        entities: Sequence[str] | None = None,
        top: int | None = None,
        depth: int | None = None,
        since: date | datetime | When | None = None,
        until: date | datetime | When | None = None,
        vector: Sequence[float] | None = None,
        embed: bool | None = None,
        timeout: float | None = None,
    ) -> RecallResult:
        """Search ``graph`` for facts and return them ranked by relevance.

        ``query`` is a whole question, sent as one quoted phrase term. So
        natural language travels verbatim, not as bare words that would collide
        with the grammar's reserved words. Pass any number of ``keywords``
        positionally as extra terms. Each is quoted when it needs to be (see
        :mod:`fraise_sdk.query`). A recall needs at least one seed: a query,
        keywords, a vector, or a ``topics``/``entities`` anchor. ``top`` caps
        the number of results.

        ``depth`` picks the retrieval lane, 0 to 2. Lane 0 searches the text
        and vector indices only. Lane 1 lets topics and entities that clearly
        concentrate the matches transmit to the facts filed under them. Lane 2
        admits them at their fair share, for maximum recall. Without ``depth``,
        the server's configured lane applies. The graph is entered only through
        a named topic or entity. So a lane above 0 has no effect on a recall
        without one, and the recall comes back with a warning.

        ``since`` and ``until`` keep the facts that happened inside a window:
        ``since`` from its time on, ``until`` before it. Each is a ``date``,
        read as the start of that day in UTC, a ``datetime``, or a
        :class:`~fraise_sdk.query.When`, the time another fact holds:
        ``until=When("regatta")`` keeps what happened before the regatta began.
        A fact given no time of its own happened when it was said, and one not
        given that either when the server wrote it. A datetime with no time
        zone is read as UTC, as in :meth:`remember`.

        For semantic search, a vector is attached as in :meth:`remember`. An
        explicit ``vector`` wins. Otherwise, if the client has an embedder, it
        encodes the ``query`` phrase, or the space-joined ``keywords`` when
        there is no query. ``embed`` overrides this per call. A ``When`` in
        ``since`` or ``until`` is encoded the same way from its own text and
        sent as a vector of its own, so it finds a fact worded differently
        from it. An explicit ``vector`` is the recall's alone.

        Any warnings the server attached are listed on the result's
        ``warnings`` and emitted as :class:`FraiseWarning`. A warning means the
        query ran, but something in it cannot help or may not be what was
        meant.
        """
        return self._recall(
            keywords,
            explain=False,
            graph=graph,
            query=query,
            topics=topics,
            entities=entities,
            top=top,
            depth=depth,
            since=since,
            until=until,
            vector=vector,
            embed=embed,
            timeout=timeout,
        )

    def explain(
        self,
        *keywords: str,
        graph: int = 0,
        query: str | None = None,
        topics: Sequence[str] | None = None,
        entities: Sequence[str] | None = None,
        top: int | None = None,
        depth: int | None = None,
        since: date | datetime | When | None = None,
        until: date | datetime | When | None = None,
        vector: Sequence[float] | None = None,
        embed: bool | None = None,
        timeout: float | None = None,
    ) -> RecallResult:
        """Recall as :meth:`recall` does, with each hit's score explained.

        It takes the same arguments and builds the same recall, written behind
        the ``explain`` prefix (``explain recall@<graph> ...``), and sends it
        through ``POST /api/v1/q``. The server runs it exactly as written, so
        the hits and their order are the ones :meth:`recall` returns. Each hit's
        ``explain`` says whether it seeded the recall and the recency factor
        its relevance was decayed by, and lists the per-source sightings (text,
        vector, graph or anchor) that relevance was folded from. The result's
        ``explain`` carries what the search measured about the query: the
        background rate, the admission bar at each depth, how many facts each
        source seeded, the terms the text index read and the time each source
        took. On a recall bounded by a :class:`~fraise_sdk.query.When`, it
        also carries what each when answered, explained in turn, so it shows
        which fact a bound was read from. Use it to see why a fact ranked where
        it did. For example, it shows whether a multi-hop miss was reached
        through the graph and ranked out, or never reached at all. The
        breakdown makes the response larger, so use :meth:`recall` when the
        ranking is all you need.

        Returns:
            The ranked result, as :meth:`recall` returns it, with ``explain``
            set on the result and on every hit. A recall of a graph that holds
            nothing is answered 204 with no body, so its result is ``empty``
            and carries no ``explain``.
        """
        return self._recall(
            keywords,
            explain=True,
            graph=graph,
            query=query,
            topics=topics,
            entities=entities,
            top=top,
            depth=depth,
            since=since,
            until=until,
            vector=vector,
            embed=embed,
            timeout=timeout,
        )

    def describe(
        self,
        *keywords: str,
        graph: int = 0,
        query: str | None = None,
        topics: Sequence[str] | None = None,
        entities: Sequence[str] | None = None,
        top: int | None = None,
        depth: int | None = None,
        since: date | datetime | When | None = None,
        until: date | datetime | When | None = None,
        vector: Sequence[float] | None = None,
        embed: bool | None = None,
        timeout: float | None = None,
    ) -> Catalogue:
        """Describe what a recall reaches: its shape, not its facts.

        It takes the arguments :meth:`recall` takes and sends the same recall
        with ``describe`` in front. The server answers with a catalogue of
        every fact the recall reaches, not only its first ``top``: how many
        there are, when they happened, and the topics and entities they are
        filed under, with how many facts each files. Use it before a first
        recall, to learn how memory is filed.

        Unlike a recall it needs no seed. Given nothing but ``graph`` it
        describes the whole graph. Given ``topics`` or ``entities`` alone it
        describes what is filed under them and the anchors filed beside them,
        each counted by the facts it shares with them. Given a query or
        keywords it describes the topics and entities the matching facts are
        filed under. ``top`` caps how many topics and how many entities are
        listed, and ``since`` and ``until`` bound the facts counted.

        A describe sends no vector of its own unless asked. A vector ranks
        every fact that holds one, so a describe sent with one reaches each of
        them rather than the facts its words match. Pass ``embed=True`` to
        have the embedder encode the describe as :meth:`recall` would, or an
        explicit ``vector``. A ``When`` bound is embedded as :meth:`recall`
        embeds it either way: it answers with its best match, so the describe
        counts the window the recall would.

        Returns:
            The catalogue. ``empty`` is True when the graph holds nothing.
        """
        status, body = self._read(
            keywords,
            describe=True,
            explain=False,
            graph=graph,
            query=query,
            topics=topics,
            entities=entities,
            top=top,
            depth=depth,
            since=since,
            until=until,
            vector=vector,
            embed=embed,
            timeout=timeout,
        )
        results = body.get("results") or {}
        return Catalogue.from_json(
            results.get("catalogue") or {},
            warnings=body.get("warnings"),
            graph=graph,
            empty=status == NO_CONTENT,
        )

    def _recall(
        self,
        keywords: Sequence[str],
        *,
        explain: bool,
        graph: int,
        query: str | None,
        topics: Sequence[str] | None,
        entities: Sequence[str] | None,
        top: int | None,
        depth: int | None,
        since: date | datetime | When | None,
        until: date | datetime | When | None,
        vector: Sequence[float] | None,
        embed: bool | None,
        timeout: float | None,
    ) -> RecallResult:
        """Build, send and parse a recall, behind the ``explain`` prefix or not.

        :meth:`recall` and :meth:`explain` share this path. So they build the
        same recall and vector, the prefix aside, and an explanation always
        matches the ranking :meth:`recall` would return.
        """
        status, body = self._read(
            keywords,
            describe=False,
            explain=explain,
            graph=graph,
            query=query,
            topics=topics,
            entities=entities,
            top=top,
            depth=depth,
            since=since,
            until=until,
            vector=vector,
            embed=embed,
            timeout=timeout,
        )
        results = body.get("results") or {}
        return RecallResult.from_json(
            results,
            warnings=body.get("warnings"),
            empty=status == NO_CONTENT,
        )

    def _read(
        self,
        keywords: Sequence[str],
        *,
        describe: bool,
        explain: bool,
        graph: int,
        query: str | None,
        topics: Sequence[str] | None,
        entities: Sequence[str] | None,
        top: int | None,
        depth: int | None,
        since: date | datetime | When | None,
        until: date | datetime | When | None,
        vector: Sequence[float] | None,
        embed: bool | None,
        timeout: float | None,
    ) -> tuple[int, dict]:
        """Build and send a recall, or the describe of one, and return the response.

        :meth:`recall`, :meth:`explain` and :meth:`describe` share this path.
        So a describe pictures the very recall :meth:`recall` would run, with
        the same query string and vectors, ``describe`` in front.

        Returns:
            The response's status and decoded body.
        """
        embed_text = query if query is not None else " ".join(keywords)
        # A describe's own vector would reach every fact that holds one, so it
        # is encoded only when asked. Its whens still pick their best match,
        # and are encoded below as a recall's are.
        resolved = self._resolve_vector(
            vector, embed_text, bool(embed) if describe else embed
        )
        # A when is a search of its own, so its text is embedded as the
        # recall's is and bound under the name of the bound it sits in.
        bound_vectors = {
            param: self._resolve_vector(
                None,
                bound.query if bound.query is not None else " ".join(bound.keywords),
                embed,
            )
            for param, bound in (
                (_query.SINCE_VECTOR_PARAM, since),
                (_query.UNTIL_VECTOR_PARAM, until),
            )
            if isinstance(bound, When)
        }
        # A describe answers with a catalogue, which has no ranking to
        # explain, so only a recall takes the prefix.
        build = (
            _query.build_describe
            if describe
            else functools.partial(_query.build_recall, explain=explain)
        )
        text = build(
            keywords=list(keywords),
            graph=graph,
            query=query,
            topics=topics,
            entities=entities,
            top=top,
            depth=depth,
            since=since,
            until=until,
            with_vector=resolved is not None,
            with_since_vector=bound_vectors.get(_query.SINCE_VECTOR_PARAM) is not None,
            with_until_vector=bound_vectors.get(_query.UNTIL_VECTOR_PARAM) is not None,
        )
        self._warn_naive(since, until)
        parameters = {
            param: bound
            for param, bound in (
                (_query.VECTOR_PARAM, resolved),
                *bound_vectors.items(),
            )
            if bound is not None
        }
        return self._post(text, parameters=parameters, timeout=timeout)

    def query(
        self,
        text: str,
        *,
        parameters: dict[str, list[float]] | None = None,
        timeout: float | None = None,
    ) -> dict:
        """Send a raw query string and return the decoded JSON body.

        Use it for queries the typed helpers do not cover. The text is sent
        exactly as written, and the server does the checking.

        The body's shape follows the query. A recall answers with ``results``,
        a describe with a ``catalogue`` inside ``results``, a write with
        ``{"status": "ok"}``. An explained recall (``explain recall ...``)
        answers with ``results`` that also carry ``explain`` blocks, one per
        hit and one for the query.
        ``RecallResult.from_json(body.get("results") or {}, body.get("warnings"))``
        types either recall, blocks included. A read of a graph that holds
        nothing is answered 204 with no body, which decodes to ``{}``.
        :meth:`recall` reads that status, so prefer it when you need to tell an
        empty graph from a miss.

        Any ``warnings`` the server attached to a successful response are
        emitted as :class:`FraiseWarning`, as they are for the typed helpers.
        Silence them by category with
        ``warnings.filterwarnings("ignore", category=FraiseWarning)``.

        Raises :class:`FraiseError` on a timeout or an unreachable server, and
        :class:`FraiseAPIError` on any non-2xx response.
        """
        _, body = self._post(text, parameters=parameters, timeout=timeout)
        return body

    def _post(
        self,
        text: str,
        *,
        parameters: dict[str, list[float]] | None = None,
        timeout: float | None = None,
    ) -> tuple[int, dict]:
        """Send a query and return the response status beside its decoded body.

        Every query the client sends goes through here, including
        :meth:`query`'s. It is separate from that method because a 204 carries
        its meaning in the status line: the graph searched holds nothing.
        :meth:`query` returns only the body, which is empty for a 204.

        Args:
            text: the raw query string.
            parameters: out-of-band vector bindings the query references.
            timeout: per-call override of the client's timeout.

        Returns:
            The HTTP status code and the decoded JSON body, ``{}`` when the
            response carried none. A failure raises as :meth:`_request` says.
        """
        payload: dict[str, object] = {"query": text}
        if parameters:
            payload["parameters"] = parameters
        return self._request(
            self._session.post, QUERY_PATH, timeout=timeout, json=payload
        )

    def _request(
        self,
        send: Callable[..., requests.Response],
        path: str,
        *,
        timeout: float | None = None,
        **kwargs: object,
    ) -> tuple[int, dict]:
        """Send one request and return the response status beside its decoded body.

        Every call that must not mistake a failure for an answer goes through
        here: the queries, via :meth:`_post`, and :meth:`stats`. Only
        :meth:`health` and :meth:`server_version` read the health endpoint
        themselves, because they answer a failure with a value. So every such
        call is sent again when the server sheds it, as :meth:`_backoff` says.

        Args:
            send: the session method for the request's verb, such as
                ``self._session.get``.
            path: the route, relative to the base url.
            timeout: per-call override of the client's timeout, which bounds
                each attempt.
            **kwargs: passed to ``send`` as they are, e.g. the ``json`` body.

        Returns:
            The HTTP status code and the decoded JSON body, ``{}`` when the
            response carried none.

        Raises:
            FraiseError: if the request times out or the server is unreachable.
            FraiseAPIError: if the server answers with a non-2xx status, after
                any retries a shed request was given.
        """
        effective_timeout = self.timeout if timeout is None else timeout
        attempt = 0
        while True:
            try:
                response = send(
                    f"{self.base_url}{path}", timeout=effective_timeout, **kwargs
                )
            except requests.Timeout as exc:
                raise FraiseError(
                    f"fraise at {self.base_url} timed out after {effective_timeout}s — "
                    f"large graphs may need a higher timeout (pass timeout=... to "
                    f"FraiseClient() or to this call)"
                ) from exc
            except requests.RequestException as exc:
                raise FraiseError(
                    f"could not reach fraise at {self.base_url}: {exc}"
                ) from exc
            wait = self._backoff(response, attempt)
            if wait is None:
                break
            time.sleep(wait)
            attempt += 1

        # Decode first, so an error body's ``error`` field can be surfaced
        # verbatim. A body that is not JSON, such as a 204's or a proxy's error
        # page, decodes to {}.
        try:
            body = response.json()
        except ValueError:
            body = {}

        if not response.ok:
            message = body.get("error") if isinstance(body, dict) else None
            raise FraiseAPIError(
                response.status_code, message or response.text or "unknown error"
            )

        body = body if isinstance(body, dict) else {}

        # Surface the server's warnings through Python's own channel. The query
        # ran and the results are valid, but the server flagged something the
        # caller may want to change. Each message gets its own FraiseWarning,
        # so a caller can react to one or silence them all.
        for message in body.get("warnings") or []:
            warn(message, FraiseWarning, skip_file_prefixes=SDK_FILES)

        return response.status_code, body

    def _backoff(self, response: requests.Response, attempt: int) -> float | None:
        """Return how long to wait before sending a shed request again.

        A request is shed when the server answers a status in
        :data:`~fraise_sdk.constants.RETRY_STATUSES`. The server answers those
        before it queues the query, so the query has not run, and a write is
        sent again as a read is. Waits double from the client's ``backoff``
        and are capped at :data:`~fraise_sdk.constants.MAX_BACKOFF_SECONDS`. A
        ``Retry-After`` on the response sets the wait in their place.

        Args:
            response: the server's answer to the attempt.
            attempt: how many times the request was sent before this one.

        Returns:
            The seconds to wait, or ``None`` when the response is final: it was
            not shed, the client's retries are spent, or its ``Retry-After``
            asks for longer than the cap.
        """
        if response.status_code not in RETRY_STATUSES or attempt >= self.retries:
            return None
        asked = _retry_after(response.headers.get("Retry-After"))
        if asked is None:
            # The doubling stops at the largest power of two a float holds.
            # Past it, the product would raise OverflowError rather than meet
            # the cap, which a positive backoff has reached long before.
            doublings = min(attempt, sys.float_info.max_exp - 1)
            return min(MAX_BACKOFF_SECONDS, self.backoff * 2**doublings)
        return asked if asked <= MAX_BACKOFF_SECONDS else None

    def _resolve_vector(
        self,
        vector: Sequence[float] | None,
        text: str,
        embed: bool | None,
    ) -> list[float] | None:
        """Return the vector to send: an explicit one, else ``text`` encoded, or None.

        ``embed`` is a three-way switch: ``True`` requires an embedder, ``False``
        never encodes, ``None`` encodes only if an embedder is configured. Blank
        ``text`` is never encoded.

        Raises:
            FraiseError: if ``embed`` is ``True`` and the client has no embedder.
        """
        if vector is not None:
            return [float(x) for x in vector]
        if embed is False:
            return None
        if embed is True and self._embed_fn is None:
            raise FraiseError(
                "embed=True but this client has no embedder; construct it with "
                "FraiseClient(..., embedder=...)"
            )
        if self._embed_fn is None or not text.strip():
            return None
        return [float(x) for x in self._embed_fn(text)]

    def _resolve_anchors(
        self,
        value: str,
        graph: int,
        topics: Sequence[str] | None,
        entities: Sequence[str] | None,
        extract: bool | None,
    ) -> tuple[Sequence[str] | None, Sequence[str] | None, list[Anchor]]:
        """Return the anchors to file ``value`` under, and those extracted for it.

        ``extract`` is the same three-way switch as ``embed``: ``True``
        requires an extractor, ``False`` never extracts, ``None`` extracts only
        if one is configured. The extractor reads ``value`` in ``graph``'s
        context. If it fails, only the extracted anchors are lost. A failure is
        a raised error, or an answer that is not a list of anchors. The given
        anchors are returned, and a :class:`FraiseWarning` says why. So the
        fact is never lost to its tagging.

        Returns:
            The topics and the entities to file ``value`` under, then the
            extracted anchors alone. The topics and entities hold the given
            values first, then the extracted ones. The extracted anchors are
            empty when nothing was extracted.

        Raises:
            FraiseError: if ``extract`` is ``True`` and the client has no
                extractor.
        """
        if extract is False:
            return topics, entities, []
        if extract is True and self._extract_fn is None:
            raise FraiseError(
                "extract=True but this client has no extractor; construct it with "
                "FraiseClient(..., extractor=...)"
            )
        if self._extract_fn is None:
            return topics, entities, []
        try:
            # Each anchor's fields are read here, inside the try, so an answer
            # that is not a list of anchors fails as an extraction.
            found = [
                Anchor(value=anchor.value, type=anchor.type)
                for anchor in self._extract_fn(value, self._context(graph))
            ]
        except Exception as exc:
            warn(
                f"anchor extraction failed ({exc!r}); the fact is stored without "
                "extracted anchors",
                FraiseWarning,
                skip_file_prefixes=SDK_FILES,
            )
            return topics, entities, []
        return (
            _with_extracted(topics, [a.value for a in found if a.type == "topic"]),
            _with_extracted(entities, [a.value for a in found if a.type == "entity"]),
            found,
        )

    def _warn_naive(self, *times: object) -> None:
        """Warn, once per client, when a datetime among ``times`` has no time zone.

        The builder reads such a datetime as UTC. That may not be the zone the
        caller's clock was in, and nothing in the stored fact says which was
        meant, so the reading is named while the caller can still change it.
        ``times`` are the values the builder wrote a time from, one each: a
        time or an interval, which is searched at both its edges. Anything
        else among them holds no datetime of the caller's and is passed over.

        Warns:
            FraiseWarning: for the first such datetime this client is given.
        """
        if self._warned_naive:
            return
        for value in times:
            if isinstance(value, Interval):
                self._warn_naive(value.start, value.end)
            elif isinstance(value, datetime) and value.utcoffset() is None:
                self._warned_naive = True
                warn(
                    f"{value!r} has no time zone, so it was read as UTC; give "
                    "it a tzinfo to place it in another zone. A client reports "
                    "this once, however many it is given",
                    FraiseWarning,
                    skip_file_prefixes=SDK_FILES,
                )
            if self._warned_naive:
                return

    def _context(self, graph: int) -> Context:
        """Return ``graph``'s context, built from the facts stored there so far."""
        return Context(
            recent=tuple(self._recent[graph]),
            vocabulary=tuple(
                anchor
                for anchor, _ in self._vocabulary[graph].most_common(MAX_VOCABULARY)
            ),
        )

    def _learn(self, graph: int, value: str, found: Sequence[Anchor]) -> None:
        """Add a stored fact, and the anchors extracted for it, to ``graph``'s context.

        An anchor is counted as the server stores it, trimmed and in lower
        case. It counts once per fact, so the most used anchor is the one filed
        on the most facts. A tie keeps the order of first use, so a graph's
        history produces the same prompt on every run.
        """
        self._recent[graph].append(value)
        filed = dict.fromkeys(
            Anchor(value=anchor.value.strip().lower(), type=anchor.type)
            for anchor in found
            if anchor.value.strip()
        )
        self._vocabulary[graph].update(filed.keys())
