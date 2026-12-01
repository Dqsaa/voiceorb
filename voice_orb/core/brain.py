"""
The "brain": sends text to Claude and runs any tools it asks for.

Try it without a mic:  python -m voice_orb.main --text

HOW TOOL USE WORKS (one "turn")
-------------------------------
1. We send Claude the conversation plus the list of tools.
2. If Claude wants a tool, the reply has stop_reason == "tool_use" and
   contains tool_use blocks like {name: "set_volume", input: {"level": 30}}.
3. We run the tool and send the result back as a "tool_result".
4. Repeat until Claude replies with plain text (stop_reason == "end_turn").

Replies are streamed: each finished sentence is handed to on_sentence() right
away, so the assistant can start speaking it while Claude writes the rest.
"""

import re

import anthropic

from voice_orb import config, timing, tools

# Server-side refusal fallback: if Claude declines a request for safety
# reasons, the API automatically retries it on a suitable fallback model.
# Only some models support it, so we only turn it on for those.
FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-fable-5-1"}

# No extended thinking for voice: answers start sooner. Only models that accept
# thinking "disabled" at low effort (Opus 5.5, for one, rejects it: it uses low effort instead).
THINKING_OFF_MODELS = {"claude-haiku-5-5"}

SENTENCE_END = re.compile(r"(?<=[.!?])\s+")  # ". " / "! " / "? " - but not "3.5"


class Brain:
    def __init__(self):
        if not config.API_KEY:
            raise RuntimeError(
                "ANTHROPIC_API_KEY is missing. Copy .env.example to .env and add your key."
            )
        # The client reads ANTHROPIC_API_KEY from the environment automatically.
        self.client = anthropic.Anthropic()
        # Past turns as plain text: [{"role": "user", ...}, {"role": "assistant", ...}, ...]
        # We store only the final text of each turn (not the tool calls), which
        # keeps history short and safe to trim from the front.
        self.history = []
        # True if the last ask() hit an API error (the desktop app uses this
        # to flash the orb red). The reply text still explains what happened.
        self.last_failed = False

    def ask(self, user_text, on_sentence=None):
        """
        Send one user message, handle tools, and return Claude's whole reply text.
        on_sentence: optional, called with each sentence of the reply as soon as it's written.
        (If the reply is an error message instead, it isn't passed to on_sentence.)
        """
        tools.new_turn()
        # messages for THIS turn = remembered history + the new question.
        # Within a turn we only ever append to this list (never edit it).
        messages = self.history + [{"role": "user", "content": user_text}]

        self.last_failed = True  # set back to False below if all goes well
        try:
            reply = self._run_turn(messages, on_sentence)
        except anthropic.AuthenticationError:
            return "My API key was rejected. Please check the key in your .env file."
        except anthropic.RateLimitError:
            return "I'm being rate limited right now. Try again in a minute."
        except anthropic.APIConnectionError:
            return "I can't reach the internet right now."
        except anthropic.APIStatusError as e:
            print(f"(API error {e.status_code}: {e.message})")
            return "Sorry, something went wrong talking to Claude."
        self.last_failed = False

        # Remember this exchange, then trim to the last N turns (2 messages each).
        self.history.append({"role": "user", "content": user_text})
        self.history.append({"role": "assistant", "content": reply})
        self.history = self.history[-config.MAX_HISTORY_TURNS * 2:]
        return reply

    def _call_claude(self, messages, on_sentence, call_number):
        """One streamed API request. Passes finished sentences to on_sentence as they arrive."""
        params = dict(
            model=config.MODEL,
            max_tokens=config.MAX_TOKENS,
            system=config.SYSTEM_PROMPT,
            tools=tools.get_tool_definitions(),
            messages=messages,
            output_config={"effort": config.EFFORT},
        )
        if config.MODEL in THINKING_OFF_MODELS:
            params["thinking"] = {"type": "disabled"}
        if config.MODEL in FALLBACK_MODELS:
            stream = self.client.beta.messages.stream(
                **params, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        else:
            stream = self.client.messages.stream(**params)

        start, first_text, pending = timing.now(), None, ""
        with stream as events:
            for text in events.text_stream:
                if first_text is None:
                    first_text = timing.now() - start
                pending += text
                *done, pending = SENTENCE_END.split(pending)
                for sentence in done:
                    if on_sentence:
                        on_sentence(sentence)
            response = events.get_final_message()
        if pending.strip() and on_sentence and response.stop_reason != "refusal":
            on_sentence(pending)
        timing.log(f"claude call {call_number}", start,
                   f"(first words after {first_text:.2f}s, stop: {response.stop_reason})"
                   if first_text is not None else f"(stop: {response.stop_reason})")
        return response

    def _run_turn(self, messages, on_sentence=None):
        for call_number in range(1, config.MAX_TOOL_ROUNDS + 1):
            response = self._call_claude(messages, on_sentence, call_number)

            if response.stop_reason == "refusal":
                return "Sorry, I can't help with that."

            if response.stop_reason != "tool_use":
                # Done: collect the text blocks (skip thinking blocks etc.)
                text = " ".join(b.text for b in response.content if b.type == "text")
                return text.strip() or "Done."

            # Claude wants to use one or more tools. First add its message
            # (with the tool_use blocks) to the conversation, unchanged.
            messages.append({"role": "assistant", "content": response.content})

            # Run every requested tool and send ALL results back in ONE message.
            results = []
            for block in response.content:
                if block.type == "tool_use":
                    start = timing.now()
                    output, is_error = tools.run_tool(block.name, block.input)
                    timing.log(f"tool {block.name}", start)
                    print(f"  [tool] {block.name}({block.input}) -> {output}")
                    results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,  # must match the request's id
                        "content": output,
                        "is_error": is_error,
                    })
            messages.append({"role": "user", "content": results})

        return "Sorry, that took too many steps."
