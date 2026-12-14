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

"""Built-in Fraise memory tools for the OpenAI Agents SDK.

`recall_tool` and `remember_tool` wrap a :class:`~fraise_sdk.client.FraiseClient`
as `FunctionTool`s that an ``agents.Agent`` can call directly. `memory_tools`
returns both at once::

    from agents import Agent
    from fraise_sdk import FraiseClient
    from fraise_sdk.integrations.openai_agents import memory_tools

    fraise = FraiseClient("http://localhost:9876")
    agent = Agent(
        name="Assistant",
        instructions="Remember useful facts and recall them when relevant.",
        tools=memory_tools(fraise),
    )

The tools are bound to one graph (default 0). So the agent decides *what* to
store and retrieve, never *where*. The memory partition is an application
concern, not something the model should pick.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fraise_sdk.client import FraiseClient
from fraise_sdk.constants import DEFAULT_TOP, MAX_DEPTH
from fraise_sdk.errors import FraiseError
from fraise_sdk.integrations.render import render_hit
from fraise_sdk.providers import Embedder, EmbedderLike, resolve_embedder

try:
    from agents import FunctionTool, function_tool
    from pydantic import Field
except ImportError as exc:  # pragma: no cover - exercised only without the extra
    raise ImportError(
        "The OpenAI Agents integration requires the 'openai-agents' package. "
        "Install it with:  pip install 'fraise-sdk[openai-agents]'"
    ) from exc


def recall_tool(
    client: FraiseClient,
    *,
    graph: int = 0,
    embedder: Embedder | EmbedderLike | None = None,
    name: str = "recall_memory",
) -> FunctionTool:
    """Build a tool that searches long-term memory and returns matching facts.

    Pass an ``embedder`` and the recall vectorises implicitly. It encodes its
    keywords through the embedder and searches by that vector too. Omit it and
    the recall is keyword-only.
    """
    encode = resolve_embedder(embedder)

    def recall_memory(
        keywords: list[str],
        top: int = DEFAULT_TOP,
        depth: Annotated[int | None, Field(ge=0, le=MAX_DEPTH)] = None,
    ) -> str:
        """Search long-term memory for facts related to the given keywords.

        Call this before answering when the user refers to something they may
        have told you earlier, or whenever prior context would help.

        Args:
            keywords: Salient words to search for — names, topics, or nouns from
                the question. Provide several for a broader search.
            top: Maximum number of facts to return, most relevant first.
            depth: Retrieval lane, 0 to 2. 0 searches the text and vector
                indices only; 1 also lets topics and entities that clearly
                concentrate the matches pull in the facts filed under them; 2
                admits them at their fair share for maximum recall. The graph
                lanes need a topic or entity on the recall, which this tool
                does not name, so omit it and the server's default applies.

        """
        vector = encode(" ".join(keywords)) if encode and keywords else None
        try:
            result = client.recall(
                *keywords, graph=graph, top=top, depth=depth, vector=vector, embed=False
            )
        except FraiseError as exc:
            return f"memory lookup failed: {exc}"
        if result.empty:
            return "Nothing has been stored in memory yet."
        if not result.hits:
            return "No stored facts matched those keywords."
        return "\n".join(render_hit(hit) for hit in result.hits)

    return function_tool(
        recall_memory,
        name_override=name,
        description_override="Search the assistant's long-term memory for facts "
        "related to some keywords and return them ranked by relevance. Each "
        "fact comes back with its dates in front: when it was said and when "
        "what it states happened, as one date where the two are the same.",
    )


def remember_tool(
    client: FraiseClient,
    *,
    graph: int = 0,
    embedder: Embedder | EmbedderLike | None = None,
    name: str = "remember_fact",
) -> FunctionTool:
    """Build a tool that stores a single fact in long-term memory.

    Pass an ``embedder`` and the fact is vectorised implicitly. The embedder
    encodes it, and the fact is stored with its vector. Omit it to store text
    only.
    """
    encode = resolve_embedder(embedder)

    def remember_fact(
        fact: str,
        topics: list[str] | None = None,
        entities: list[str] | None = None,
        said: date | None = None,
        occurred: list[date] | None = None,
    ) -> str:
        """Store a fact in long-term memory so it can be recalled in later turns.

        Use this when the user shares something durable worth remembering — a
        preference, a name, a decision. Store one self-contained fact per call.

        Args:
            fact: A single, self-contained statement to remember.
            topics: Optional subject tags grouping related facts (e.g. "color",
                "travel"); facts sharing a topic become reachable together.
            entities: Optional named things the fact is about — a person, place,
                or object (e.g. "anne").
            said: When the fact was said, given once: the ISO date of the
                message it comes from (e.g. "2026-01-15"). A fact given none
                was said when it was written.
            occurred: When what the fact states happened, one ISO date for
                each time it happened (e.g. ["2026-01-14"]). A fact given none
                happened when it was said.

        """
        vector = encode(fact) if encode else None
        try:
            client.remember(
                fact,
                graph=graph,
                topics=topics,
                entities=entities,
                said=said,
                occurred=occurred,
                vector=vector,
                embed=False,
            )
        except FraiseError as exc:
            return f"could not store the fact: {exc}"
        return f"Stored: {fact}"

    return function_tool(
        remember_fact,
        name_override=name,
        description_override="Store a single self-contained fact in the "
        "assistant's long-term memory for later recall. said and occurred date "
        "the fact: when it was said, and when what it states happened. Give "
        "them whenever the conversation tells you, so the dates a later recall "
        "prints in front of the fact are the conversation's.",
    )


def memory_tools(
    client: FraiseClient,
    *,
    graph: int = 0,
    embedder: Embedder | EmbedderLike | None = None,
) -> list[FunctionTool]:
    """Return both memory tools (recall + remember) bound to one graph.

    It is a convenience for the common case: ``tools=memory_tools(fraise)``.
    Pass an ``embedder`` to make the tools vectorise implicitly. Recall and
    remember then encode their text through it and send the vector along.
    """
    return [
        recall_tool(client, graph=graph, embedder=embedder),
        remember_tool(client, graph=graph, embedder=embedder),
    ]
