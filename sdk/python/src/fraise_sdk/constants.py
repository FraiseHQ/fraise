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
"""Constants used in this project."""

import os

DEFAULT_BASE_URL = "http://localhost:9876"
DEFAULT_TIMEOUT_SECONDS = 30.0

# The statuses a request is sent again on: a 429, when the queue it waits on
# stayed full, and a 503, when the server is shutting down. The server answers
# both before it queues the query, so the query has not run, and sending a
# write again cannot store it twice.
RETRY_STATUSES = frozenset({429, 503})

# How a shed request is retried. Each wait doubles the one before it, from the
# client's backoff, and none exceeds MAX_BACKOFF_SECONDS. A Retry-After asking
# for longer ends the retries instead: retrying sooner would ignore it, and
# waiting it out would block the caller past the bound.
DEFAULT_RETRIES = 3
DEFAULT_BACKOFF_SECONDS = 0.5
MAX_BACKOFF_SECONDS = 30.0

# The route every query is posted to. An explained recall is a recall written
# behind the explain prefix, so it is a statement like any other and travels
# the same route.
QUERY_PATH = "/api/v1/q"

# The per-graph snapshot route. The server computes it on demand from the live
# graphs, one entry per allocated graph. So it reads the store, never a cache.
STATS_PATH = "/api/v1/stats"

# 204 No Content is how the server answers a recall of a graph that holds
# nothing. It is a success, not an error, and it has no body. The status itself
# tells "nothing is stored here" apart from "nothing matched".
NO_CONTENT = 204

# Server versions this SDK is verified against. Keep in sync with COMPATIBILITY.md
# and bump when a release starts relying on newer server behaviour.
SUPPORTED_SERVER = ">=0.4.0,<0.5.0"
SERVER_MIN = (0, 4, 0)
SERVER_MAX_EXCLUSIVE = (0, 5, 0)

# Name bound to the out-of-band vector in the request parameters.
VECTOR_PARAM = "v"

# Names bound to the vectors of the whens in a recall's since and until. Each
# when is a search of its own, so it takes its own vector beside the recall's.
# A name is a bare word that is not reserved, so neither can be the clause's
# own word: $since would read as the keyword, not as a name.
SINCE_VECTOR_PARAM = "vsince"
UNTIL_VECTOR_PARAM = "vuntil"

# The highest graph a query can name. The selector is a uint8, so the builders
# refuse a larger one before anything is sent. Which graphs up to it exist
# depends on the server's num-graphs setting. Only the server checks that.
MAX_GRAPH = 255

# How much context a message is tagged with (providers.base.Context). Three
# messages back is far enough to resolve "she" or "the agency" to what a nearby
# message named. Fifty anchors cover a conversation's recurring subjects. An
# anchor past them is still counted, and offered once it is used more. Both
# bound the prompt that every extracting remember pays for.
MAX_RECENT = 3
MAX_VOCABULARY = 50

# The grammar's reserved words, mirroring the server's keyword table. A bare
# term that spells one of these is syntax wherever a term stands. So the
# builder must know them to quote them.
KEYWORDS = frozenset(
    {
        "recall",
        "remember",
        "forget",
        "update",
        "when",
        "topic",
        "entity",
        "since",
        "until",
        "top",
        "depth",
        "said",
        "occurred",
        "vec",
        "explain",
        "describe",
    }
)

# The times of a fact a when can read: when what it states happened, when it
# was said, and when it was written. The grammar reads no other name after
# ``when:``, so the builder refuses one before anything is sent.
CLOCKS = ("happened", "said", "written")

# The Claude integration's server and tool names. Claude sees a tool as
# ``mcp__<server>__<tool>``. So the mcp_servers key and the allowed_tools
# entries must name the same server. `allowed_tools` builds the entries from
# these names.
DEFAULT_SERVER_NAME = "fraise_memory"
RECALL_TOOL = "recall_memory"
REMEMBER_TOOL = "remember_fact"

# The recall tool's default top, so the model need not choose one. There is no
# default depth. An omitted clause takes the lane the server is configured
# with. The tool names no topic or entity, so a lane above 0 would only draw a
# warning.
DEFAULT_TOP = 5

# The retrieval lanes are 0, 1 and 2. A search runs at most one anchor-mediated
# round, so the server rejects a larger depth at parse time. The tool's schema
# states the bound, and the tool checks it before calling. So the model gets a
# correction it can act on, not a failed round trip. An operator can only lower
# the ceiling (max-depth). The server's own rejection still surfaces as a tool
# error.
MAX_DEPTH = 2

# The SDK's own files. A warning is attributed to the first frame outside them,
# the caller's line, however deep in the SDK it was raised. A fixed stacklevel
# is right for one call path only.
SDK_FILES = (os.path.dirname(os.path.abspath(__file__)) + os.sep,)
