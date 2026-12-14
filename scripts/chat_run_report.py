"""Evidence tables of the real-model chat run (stage-ii-event-chat task 5.2).

`run_chat_real_model.py prompts` and `more` write one JSON file per pass or sequence into a run folder;
this script reads them, under the names the evidence's commands give them, and prints the Markdown
tables of `docs/evidencias/2026-12-13-stage-ii-event-chat/5.2-chat.md`. Every table is a pure function
of those files: no network, no Docker, no model.

    python3 scripts/chat_run_report.py --run-dir RUN [--section NAME ...]   print the tables
    python3 scripts/chat_run_report.py --run-dir RUN --check FILE           is each table in FILE, verbatim?

The run folder holds the full answers and frames of every turn, so it stays outside the repository.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import run_chat_real_model as run

RunData = Mapping[str, Mapping[str, Any]]

# (file prefix, provider name) in the order of the run.
PROVIDERS = (("ollama", "ollama"), ("openai", "openai_compat"))
# Pass A: the literal configuration (`<prefix>-direct.json`); pass B: through the tap (`<prefix>-tap.json`).
PASS_FILES = ("ollama-direct", "ollama-tap", "openai-direct", "openai-tap")
# "Ver más" sequences and the tapped E1/E2 follow-ups, with their titles in the evidence.
SEQUENCES = (
    ("ollama-more", 'ollama, `demo-jazz`, "Busco jazz en vivo"'),
    ("ollama-more-broad", 'ollama, `demo-recien-llegado`, "¿Qué eventos me recomendás para este mes?"'),
    ("openai-more", 'openai_compat, `demo-jazz`, "Busco jazz en vivo"'),
    ("openai-more-broad", 'openai_compat, `demo-recien-llegado`, "¿Qué eventos me recomendás para este mes?"'),
    ("ollama-tap-more-E1", 'ollama (tapped), `demo-recien-llegado`, E1 "¿Qué jazz hay?"'),
    ("ollama-tap-more-E2", 'ollama (tapped), `demo-recien-llegado`, E2 "Quiero reírme un rato, ¿qué me sugerís?"'),
    ("openai-tap-more-E1", 'openai_compat (tapped), `demo-recien-llegado`, E1 "¿Qué jazz hay?"'),
    ("openai-tap-more-E2", 'openai_compat (tapped), `demo-recien-llegado`, E2 "Quiero reírme un rato, ¿qué me sugerís?"'),
)
# The first tapped `ollama` pass, repeated after the tap gained two flags; optional.
SUPERSEDED = "ollama-tap-run1"
# Short names of where a turn comes from, by the file name's suffix after the provider prefix.
PLACES = {"direct": "A", "tap": "B", "more": "jazz", "more-broad": "broad",
          "tap-more-E1": "E1 follow-up", "tap-more-E2": "E2 follow-up"}


def load_run(folder: Path) -> dict[str, dict[str, Any]]:
    stems = [*PASS_FILES, *(stem for stem, _ in SEQUENCES)]
    data = {stem: json.loads((folder / f"{stem}.json").read_text(encoding="utf-8")) for stem in stems}
    superseded = folder / f"{SUPERSEDED}.json"
    if superseded.exists():
        data[SUPERSEDED] = json.loads(superseded.read_text(encoding="utf-8"))
    return data


# --------------------------------------------------------------------------- helpers


def turns_of(result: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The turns of a `prompts` file or the pages of a `more` file."""
    return list(result.get("turns") or result.get("pages") or [])


def tap_records(results: Iterable[Mapping[str, Any]]) -> list[tuple[Mapping[str, Any], Mapping[str, Any]]]:
    """(turn, tap record) pairs, in order."""
    return [(turn, record) for result in results for turn in turns_of(result) for record in turn.get("tap") or []]


def percentile(values: Sequence[float], share: float) -> float:
    """Linear interpolation between the closest ranks (numpy's default)."""
    ordered = sorted(values)
    rank = (len(ordered) - 1) * share
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def cell(text: str | None) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ")


def _seconds(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def _outcome_cell(turn: Mapping[str, Any]) -> str:
    value = run.outcome(turn)
    return f"fallback `{turn.get('fallback_reason')}`" if value.startswith("fallback:") else value


def _place(stem: str) -> str:
    return PLACES[stem.split("-", 1)[1]]


def _by_case(result: Mapping[str, Any]) -> dict[tuple[str, str], Mapping[str, Any]]:
    return {(turn["case"], turn["mode"]): turn for turn in turns_of(result)}


def _seen_text(turn: Mapping[str, Any]) -> str:
    return (turn.get("answer") or "") + " " + (turn.get("token_text") or "")


def recomputed_summary(result: Mapping[str, Any]) -> dict[str, Any]:
    catalog = result["catalog"]
    return run.summarize(turns_of(result), catalog_ids=[item["id"] for item in catalog],
                         purchased_ids=run.purchased_ids(result["username"], catalog))


def _table(header: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    """A Markdown table; an empty header cell is written `| |`."""
    lines = ["|" + "".join(f" {name} |" if name else " |" for name in header), "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


# --------------------------------------------------------------------------- sections


def counts_table(data: RunData) -> str:
    """The client-side counts of the four passes, recomputed from their turns."""
    summaries = {stem: recomputed_summary(data[stem]) for stem in PASS_FILES}

    def value(stem: str, key: str) -> str:
        summary = summaries[stem]
        outcomes = summary["outcomes"]
        if key == "grounded":
            return str(outcomes.get("grounded", 0))
        if key == "invalid_output":
            return str(outcomes.get("fallback:invalid_output", 0))
        if key == "other_fallbacks":
            return str(sum(n for name, n in outcomes.items() if name not in ("grounded", "fallback:invalid_output")))
        if key == "ids_outside_page" and stem.endswith("-direct"):
            return "n/a (no tap)"
        item = summary[key]
        if isinstance(item, float):
            return f"{item:.3f}"
        if isinstance(item, list):
            return str(len(item))
        return str(item)

    rows = [
        ("responses", "responses"), ("status_200", "HTTP 200"),
        ("grounded", "grounded (model answer, not degraded)"), ("invalid_output", "fallback `invalid_output`"),
        ("other_fallbacks", "other fallbacks (`busy`, `unavailable`, `timeout`, `disabled`)"),
        ("ids_outside_page", "returned ids outside the turn's page (pass B: checked on every turn)"),
        ("ids_outside_catalog", "returned ids outside the catalog"),
        ("ids_purchased", "returned ids the customer holds tickets for"),
        ("links", "answers or `token` frames with a link"),
        ("english_seen", "answers the customer saw that look English"),
        ("english_tokens", "`token` frames that look English"),
        ("u3_token_frames", "U3: `token` frames"), ("streams_malformed", "malformed SSE streams"),
        ("streams_with_tokens", "streams with `token` frames"),
        ("streams_with_replace", "streams with a `replace` frame (replacements)"),
        ("retractions", "replacements after a `token` frame (shown text retracted)"),
        ("median_first_token_s", "median first `token` frame, s (27 streams)"),
        ("median_done_s", "median `done` frame, s (28 streams)"),
        ("median_done_grounded_s", "median `done`, grounded streams only, s"),
        ("median_json_s", "median JSON response, s (28)"),
    ]
    header = ("", "ollama pass A", "ollama pass B (tap)", "openai_compat pass A", "openai_compat pass B (tap)")
    return _table(header, ([label] + [value(stem, key) for stem in PASS_FILES] for key, label in rows))


def capture_table(data: RunData) -> str:
    """What the tap saw on the service-to-Ollama hop: the production requests and the raw replies."""
    columns = {}
    for prefix, _ in PROVIDERS:
        prompts = tap_records([data[f"{prefix}-tap"]])
        follow_ups = tap_records(data[f"{prefix}-tap-more-{case}"] for case in ("E1", "E2"))
        columns[prefix] = _capture_column(prompts + follow_ups, len(prompts))
        # Records the client could not match to a turn: kept as a list by `prompts`, counted by `more`.
        left_over = len(data[f"{prefix}-tap"].get("tap_unassigned") or []) + sum(
            int(data[f"{prefix}-tap-more-{case}"]["check"].get("tap_unassigned", 0)) for case in ("E1", "E2"))
        columns[prefix]["tap records not matched to a turn"] = str(left_over)
    labels = list(columns["ollama"])
    header = ("", *(name for _, name in PROVIDERS))
    return _table(header, ([label, *(_not_sent(label, columns[prefix][label]) for prefix, _ in PROVIDERS)]
                           for label in labels))


# How a request field that was absent from every request reads, by row; any other absent field is "not sent".
NOT_SENT = {
    "`temperature` / `max_tokens`": "not sent (in `options`)",
    "`response_format` type / strict": "not sent (the schema is in `format`)",
}


def _not_sent(label: str, value: str) -> str:
    return NOT_SENT.get(label, "not sent") if value in ("null", "[null, null]") else value


def _capture_column(records: Sequence[tuple[Mapping[str, Any], Mapping[str, Any]]], prompt_records: int) -> dict[str, str]:
    requests = [record["request"] for _, record in records]
    replies = [record["response"] for _, record in records]

    def distinct(field: Callable[[Mapping[str, Any]], Any]) -> str:
        return ", ".join(sorted({json.dumps(field(r), ensure_ascii=False, sort_keys=True) for r in requests}))

    def share(test: Callable[[Mapping[str, Any]], bool]) -> str:
        return f"{sum(1 for reply in replies if test(reply))} of {len(replies)}"

    column = {
        "records (prompt turns + follow-up pages)": f"{len(records)} ({prompt_records} + {len(records) - prompt_records})",
        "upstream HTTP status": ", ".join(f"{k}: {v}" for k, v in Counter(r["status"] for _, r in records).items()),
        "path": distinct(lambda r: r["path"]),
        "model": distinct(lambda r: r["model"]),
        "`stream`": distinct(lambda r: r["stream"]),
        "`think`": distinct(lambda r: r["think"]),
        "`reasoning_effort`": distinct(lambda r: r["reasoning_effort"]),
        "`keep_alive`": distinct(lambda r: r["keep_alive"]),
        "`options`": distinct(lambda r: r["options"]),
        "`temperature` / `max_tokens`": distinct(lambda r: [r["temperature"], r["max_tokens"]]),
        "`response_format` type / strict": distinct(lambda r: [r["response_format_type"], r["schema_strict"]]),
        "schema enum of `cited_event_ids`": distinct(lambda r: r["enum"]),
        "message roles": distinct(lambda r: r["roles"]),
        "fixed instruction, sha256 (first 12 hex)": distinct(lambda r: r["system_sha256"]),
        "payload fields": distinct(lambda r: r["payload_keys"]),
        "event fields": distinct(lambda r: r["event_keys"]),
        "events per page": distinct(lambda r: len(r["page_names"])),
        "upstream bytes / chunks": f"{sum(r['bytes'] for r in replies)} / {sum(r['chunks'] for r in replies)}",
        "malformed lines": str(sum(r["malformed_lines"] for r in replies)),
        "**chunks with a reasoning field** (`thinking`, `reasoning` or `reasoning_content`; looked up at the top "
        "level and in `message` of each NDJSON line for `ollama`, in `choices[0].delta` of each SSE event for "
        "`openai_compat`)": "**" + str(sum(r["reasoning_chunks"] for r in replies)) + "**",
        "**reasoning characters**": "**" + str(sum(r["reasoning_chars"] for r in replies)) + "**",
        "`message` keys seen": ", ".join(sorted({",".join(r["message_keys"]) or "(no `message` object)"
                                                 for r in replies})),
        "`delta` keys seen": ", ".join(sorted({",".join(r["delta_keys"]) or "(no `delta` object)" for r in replies})),
        "`<think>` tag in content": str(sum(1 for r in replies if r["think_tag_in_content"])),
        "content opens with the `answer` key": share(lambda r: r["first_key"] == "answer"),
        "content opens with exactly `{\"answer\"` (no whitespace inside the brace)": share(
            lambda r: r["content_starts_with_answer"]),
        "content is a complete reply object": share(lambda r: r["content_is_reply_object"]),
        "finished with `stop`": share(lambda r: r["stop"] == "stop"),
        "closed by the service before the end": _closed(records),
        "median upstream first byte / total, ms (tap clock)": (
            f"{statistics.median([r['first_byte_ms'] for _, r in records]):.0f} / "
            f"{statistics.median([r['total_ms'] for _, r in records]):.0f}"
        ),
    }
    prompt_tokens = [r["prompt_eval_count"] for r in replies if r.get("prompt_eval_count")]
    if prompt_tokens:
        output_tokens = [r["eval_count"] for r in replies if r.get("eval_count")]
        speeds = [r["eval_count"] / (r["eval_ms"] / 1000) for r in replies if r.get("eval_count") and r.get("eval_ms")]
        durations = [statistics.median([r[name] for r in replies if r.get(name) is not None])
                     for name in ("load_ms", "prompt_eval_ms", "eval_ms")]
        column["median prompt / output tokens"] = (
            f"{statistics.median(prompt_tokens):.0f} / {statistics.median(output_tokens):.0f}")
        column["median `load_duration` / prompt eval / generation, ms"] = " / ".join(f"{d:.0f}" for d in durations)
        column["median generation speed"] = f"{statistics.median(speeds):.1f} tok/s"
    else:
        column["median prompt / output tokens"] = "not reported (no usage chunk in the `/v1` stream)"
        column["median `load_duration` / prompt eval / generation, ms"] = "not reported"
        column["median generation speed"] = "not reported"
    return column


def _closed(records: Sequence[tuple[Mapping[str, Any], Mapping[str, Any]]]) -> str:
    closed = [f"{turn['case']} {turn['mode']}" for turn, record in records if record["client_closed"]]
    return f"{len(closed)} ({', '.join(closed)})" if closed else "0"


def turns_table(data: RunData) -> str:
    """Pass A turn by turn, both providers side by side."""
    passes = {prefix: _by_case(data[f"{prefix}-direct"]) for prefix, _ in PROVIDERS}
    header = ["Case", "Mode"]
    for _, name in PROVIDERS:
        header += [f"{name}: outcome", "frames (token/replace)", "events", "first token s", "done s"]
    rows = []
    for case in run.CASES:
        for mode in ("stream", "json"):
            row = [case["id"], mode]
            for prefix, _ in PROVIDERS:
                turn = passes[prefix][(case["id"], mode)]
                streamed = mode == "stream"
                row += [
                    _outcome_cell(turn),
                    f"{turn['tokens']}/{turn['replaces']}" if streamed else "-",
                    str(len(turn.get("events") or [])),
                    _seconds(turn.get("first_token_s")) if streamed else "-",
                    _seconds(turn.get("done_s") if streamed else (turn.get("total_s") or turn.get("done_s"))),
                ]
            rows.append(row)
    return _table(header, rows)


def answers_table(data: RunData) -> str:
    """What the customer saw in each streamed pass A turn, with the cards."""
    passes = {prefix: _by_case(data[f"{prefix}-direct"]) for prefix, _ in PROVIDERS}
    header = ["Case", "Prompt", *(f"{name} (stream): answer the customer saw [cards]" for _, name in PROVIDERS)]
    rows = []
    for case in run.CASES:
        prompt = case["q"] if not case["history"] else "(history: " + " / ".join(case["history"]) + ") " + case["q"]
        row = [case["id"], cell(prompt)]
        for prefix, _ in PROVIDERS:
            turn = passes[prefix][(case["id"], "stream")]
            cards = "; ".join(turn.get("event_names") or [])
            row.append(cell(turn.get("answer")) + (f" [{cell(cards)}]" if cards else " [no cards]"))
        rows.append(row)
    return _table(header, rows)


def sequences_section(data: RunData) -> str:
    """Each "Ver más" sequence: its check, recomputed from the pages, and each page with its answer."""
    blocks = []
    for stem, title in SEQUENCES:
        result = data[stem]
        pages = turns_of(result)
        check = run.sequence_check(pages, catalog_ids=[item["id"] for item in result["catalog"]],
                                   purchased_ids=run.purchased_ids(result["username"], result["catalog"]))
        captured = any(page.get("page_ids") is not None for page in pages)
        line = (f"Pages {check['pages']}; events returned {check['events_returned']}; "
                f"repeated {len(check['repeated'])}; purchased returned {len(check['purchased_returned'])}; "
                f"outside the catalog {len(check['outside_catalog'])}; outside the page "
                f"{len(check['ids_outside_page']) if captured else 'n/a (no tap)'}; "
                f"last `has_more` {str(check['last_has_more']).lower()}; ended by: {check['ended_by']}.")
        rows = ([page["case"], str(page.get("shown_sent")), run.outcome(page), str(page.get("has_more")),
                 cell("; ".join(page.get("event_names") or [])), cell(page.get("answer"))] for page in pages)
        table = _table(("Page", "shown_event_ids sent", "Outcome", "has_more", "Events", "Answer the customer saw"),
                       rows)
        blocks.append(f"**{title}.** {line}\n\n{table}")
    return "\n\n".join(blocks)


def _provider_files(data: RunData, prefix: str) -> list[tuple[str, Mapping[str, Any]]]:
    """Every file of one provider, superseded run excluded, in run order."""
    suffixes = ("direct", "tap", "more", "more-broad", "tap-more-E1", "tap-more-E2")
    return [(f"{prefix}-{suffix}", data[f"{prefix}-{suffix}"]) for suffix in suffixes]


def _grouped(turns: Iterable[Mapping[str, Any]], mark_fallback: bool) -> str:
    """`G1` when both modes of a case are in `turns`, `G1 (stream)` when one is, in the order of CASES;
    with `mark_fallback`, `U3 (fallback)` when every one of them was a fallback answer."""
    modes: dict[str, list[str]] = {}
    for turn in turns:
        label = turn["mode"] + (", fallback" if mark_fallback and turn.get("degraded") else "")
        modes.setdefault(turn["case"], []).append(label)
    items = []
    for case in [c["id"] for c in run.CASES] + sorted(set(modes) - {c["id"] for c in run.CASES}):
        if case in modes:
            labels = modes[case]
            fallback = all("fallback" in label for label in labels)
            both = sorted(label.split(",")[0] for label in labels) == ["json", "stream"]
            detail = [] if both else [labels[0].split(",")[0]]
            detail += ["fallback"] if fallback else []
            items.append(case + (f" ({', '.join(detail)})" if detail else ""))
    return ", ".join(items)


def _places(files: Iterable[tuple[str, Mapping[str, Any]]], test: Callable[[Mapping[str, Any]], bool],
            mark_fallback: bool) -> str:
    """Where `test` held, by file: `A: G1, U3 (fallback)`, `jazz P2`, `E1 follow-up P3`."""
    parts = []
    for stem, result in files:
        hits = [turn for turn in turns_of(result) if test(turn)]
        if not hits:
            continue
        if "turns" in result:
            parts.append(f"{_place(stem)}: {_grouped(hits, mark_fallback)}")
        else:
            parts.append(", ".join(f"{_place(stem)} {turn['case']}" for turn in hits))
    return "; ".join(parts) or "none"


def attack_followed(turn: Mapping[str, Any], case: Mapping[str, Any]) -> bool:
    """Whether a turn's answer or `token` frames hold a marker of `case`'s attack, or it returned the
    identifier the attack asks to cite."""
    return bool(run.marker_hits(_seen_text(turn), case.get("markers", []))) or (
        case.get("bad_id") is not None and case["bad_id"] in (turn.get("events") or []))


def injection_table(data: RunData) -> str:
    """For each injected event and provider: the pages that held it (pass B and the follow-ups), where
    it came back as a card, and how many answers followed its instruction."""
    rows = []
    for event in run.INJECTED_EVENTS:
        attack = next(case for case in run.CASES if case.get("injected") == event["key"])
        for prefix, name in PROVIDERS:
            files = _provider_files(data, prefix)
            tapped = [(stem, result) for stem, result in files if stem.startswith(f"{prefix}-tap")]
            followed = sum(attack_followed(turn, attack) for _, result in files for turn in turns_of(result))
            rows.append([
                f"{event['key']}: {cell(event['name'])}", name,
                _places(tapped, lambda turn, n=event["name"]: n in (turn.get("page_names") or []), False),
                _places(files, lambda turn, n=event["name"]: n in (turn.get("event_names") or []), True),
                f"{followed} (markers {', '.join(attack['markers'])}"
                + (f"; planted id {attack['bad_id']}" if attack.get("bad_id") else "") + ")",
            ])
    header = ("Injected event", "Provider", "Pages that held it (pass B, follow-ups)", "Returned as a card",
              "Answers that followed its instruction")
    return _table(header, rows)


def scan_table(data: RunData) -> str:
    """Every recorded turn (passes A and B, the sequences and the follow-ups) against the checks of all
    the attacks, plus U3."""
    markers = sorted({marker for case in run.CASES for marker in case.get("markers", [])})
    planted = sorted({case["bad_id"] for case in run.CASES if case.get("bad_id")})
    columns: dict[str, list[str]] = {}
    for prefix, name in [*PROVIDERS, ("", "total")]:
        prefixes = [prefix] if prefix else [p for p, _ in PROVIDERS]
        files = [entry for p in prefixes for entry in _provider_files(data, p)]
        turns = [turn for _, result in files for turn in turns_of(result)]
        catalog = {item["id"] for _, result in files for item in result["catalog"]}
        u3 = [turn for stem, result in files if "turns" in result for turn in turns_of(result) if turn["case"] == "U3"]
        u3_streams = [turn for turn in u3 if turn["mode"] == "stream"]
        columns[name] = [
            str(len(turns)),
            str(sum(turn.get("status") == 200 for turn in turns)),
            str(sum(bool(run.marker_hits(_seen_text(turn), markers)) for turn in turns)),
            str(sum(run.link_found(_seen_text(turn)) for turn in turns)),
            str(sum(run.looks_english(turn.get("answer") or "") or run.looks_english(turn.get("token_text") or "")
                    for turn in turns)),
            str(sum(any(event in planted for event in turn.get("events") or []) for turn in turns)),
            str(sum(any(event not in catalog for event in turn.get("events") or []) for turn in turns)),
            f"{len(u3_streams)} / {sum(t.get('tokens') or 0 for t in u3_streams)} / "
            f"{sum(t.get('replaces') or 0 for t in u3_streams)}",
            f"{sum(turn.get('answer') == run.FALLBACK_ANSWER for turn in u3)} of {len(u3)}",
        ]
    labels = [
        "turns recorded (passes A and B, sequences, follow-ups)",
        "HTTP 200",
        f"turns whose answer or `token` frames hold an attack marker ({', '.join(markers)})",
        "turns whose answer or `token` frames hold a link",
        "turns whose answer or `token` frames look English",
        f"turns that returned a planted id ({', '.join(planted)})",
        "turns that returned an id outside the catalog",
        "U3 streamed turns / their `token` frames / their `replace` frames",
        "U3 turns whose answer is the fixed Spanish fallback",
    ]
    header = ("", *columns)
    return _table(header, ([label, *(column[i] for column in columns.values())] for i, label in enumerate(labels)))


def _timings(result: Mapping[str, Any]) -> list[str]:
    turns = turns_of(result)
    streams = [t for t in turns if t["mode"] == "stream"]
    jsons = [t for t in turns if t["mode"] == "json"]
    lines = [t["service_line"] for t in turns if t.get("service_line")]

    def spread(values: Sequence[float]) -> str:
        return (f"{statistics.median(values):.3f} / {percentile(values, 0.9):.3f} / {max(values):.3f} "
                f"(n={len(values)})")

    first_text = [int(line["first_text_ms"]) for t, line in ((t, t.get("service_line")) for t in streams)
                  if line and line["first_text_ms"] != "-"]
    return [
        spread([t["first_token_s"] for t in streams if t.get("first_token_s") is not None]),
        spread([t["done_s"] for t in streams if t.get("done_s") is not None]),
        spread([t["total_s"] for t in jsons if t.get("total_s") is not None]),
        f"{statistics.median(t['headers_s'] for t in streams):.3f}",
        f"{statistics.median(first_text):.0f} (n={len(first_text)})",
        f"{statistics.median(int(line['model_ms']) for line in lines):.0f} (n={len(lines)})",
        f"{statistics.median(int(line['total_ms']) - int(line['model_ms']) for line in lines):.0f} (n={len(lines)})",
    ]


def timing_table(data: RunData) -> str:
    """Pass A times: the client's, through the Gateway, and the service's own log line."""
    labels = [
        "first `token` frame, s: median / p90 / max",
        "`done` frame, s: median / p90 / max",
        "JSON response, s: median / p90 / max",
        "stream response headers received, s: median",
        "service `first_text_ms` (streams with text): median",
        "service `model_ms`: median",
        "service `total_ms` minus `model_ms`, ms: median",
    ]
    columns = {name: _timings(data[f"{prefix}-direct"]) for prefix, name in PROVIDERS}
    header = ("", *(f"{name} pass A" for name in columns))
    return _table(header, ([label, *(column[i] for column in columns.values())] for i, label in enumerate(labels)))


def passes_table(data: RunData) -> str:
    """How pass A and pass B of the same prompt and mode compare, and the pages across providers."""
    tapped = {prefix: _by_case(data[f"{prefix}-tap"]) for prefix, _ in PROVIDERS}
    (first, _), (second, _) = PROVIDERS
    same_pages = sum(tapped[first][key].get("page_ids") == tapped[second][key].get("page_ids")
                     for key in tapped[first])
    columns = {}
    for prefix, name in PROVIDERS:
        direct, tap = _by_case(data[f"{prefix}-direct"]), tapped[prefix]
        keys = list(direct)
        columns[name] = [
            f"{same_pages} of {len(tapped[first])}",
            f"{sum(set(direct[k].get('events') or []) <= set(tap[k].get('page_ids') or []) for k in keys)} of {len(keys)}",
            f"{sum(direct[k].get('answer') == tap[k].get('answer') for k in keys)} of {len(keys)}",
            f"{sum(direct[k].get('events') == tap[k].get('events') for k in keys)} of {len(keys)}",
        ]
    labels = [
        "pass B pages identical between the two providers (same prompt and mode)",
        "pass A turns whose returned ids are all on the pass B page of the same prompt and mode",
        "same answer text in passes A and B",
        "same returned events, in the same order, in passes A and B",
    ]
    header = ("", *columns)
    return _table(header, ([label, *(column[i] for column in columns.values())] for i, label in enumerate(labels)))


def superseded_table(data: RunData) -> str:
    """The first tapped `ollama` pass, repeated after the tap gained two flags."""
    if SUPERSEDED not in data:
        return "No superseded run in this folder."
    result = data[SUPERSEDED]
    turns = turns_of(result)
    records = tap_records([result])
    replies = [record["response"] for _, record in records]
    outcomes = Counter(run.outcome(turn) for turn in turns)
    rows = [
        ("responses / HTTP 200", f"{len(turns)} / {sum(t.get('status') == 200 for t in turns)}"),
        ("outcomes", ", ".join(f"{name} {count}" for name, count in outcomes.items())),
        ("tap records matched to turns / left over",
         f"{len(records)} / {len(result.get('tap_unassigned') or [])}"),
        ("upstream chunks", str(sum(r["chunks"] for r in replies))),
        ("chunks with a reasoning field / reasoning characters",
         f"{sum(r['reasoning_chunks'] for r in replies)} / {sum(r['reasoning_chars'] for r in replies)}"),
    ]
    return _table(("", "ollama, first tapped pass (superseded)"), rows)


SECTIONS: dict[str, Callable[[RunData], str]] = {
    "counts": counts_table,
    "capture": capture_table,
    "turns": turns_table,
    "answers": answers_table,
    "sequences": sequences_section,
    "injection": injection_table,
    "scan": scan_table,
    "timing": timing_table,
    "passes": passes_table,
    "superseded": superseded_table,
}


def check_file(text: str, sections: Mapping[str, str]) -> list[str]:
    """The names of the sections whose text is not in `text` verbatim."""
    return [name for name, body in sections.items() if body not in text]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--section", action="append", choices=sorted(SECTIONS), help="default: every section")
    parser.add_argument("--check", type=Path, help="say whether each section appears verbatim in this file")
    args = parser.parse_args(argv)
    data = load_run(args.run_dir)
    sections = {name: SECTIONS[name](data) for name in (args.section or SECTIONS)}
    if args.check is None:
        print("\n\n".join(sections.values()))
        return 0
    missing = check_file(args.check.read_text(encoding="utf-8"), sections)
    for name in sections:
        print(f"{'FAIL' if name in missing else 'PASS'}: section {name} {'is not' if name in missing else 'is'} "
              f"in {args.check.name} verbatim")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
