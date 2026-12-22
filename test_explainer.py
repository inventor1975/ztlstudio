# -*- coding: utf-8 -*-
"""The explainer is told the answer in words, and an empty reply goes to the next model. No network: the model is faked.

Run:  python3 test_explainer.py
"""
import providers
import translator
import zfl
import zflexamples

OK = 0


def ok(cond, what):
    global OK
    if not cond:
        raise SystemExit(f"RED: {what}")
    OK += 1


def row(name, status, **k):
    return dict({"name": name, "means": name, "status": status}, **k)


# 1. The sentence follows the disposition, not the letter of the value.
CASES = [
    ("OPEN", {"claim": "p & q", "rows": [row("p", "verified", ground="log"), row("q", "unverified")]}, "NOT SETTLED"),
    ("EARNED", {"claim": "p", "rows": [row("p", "verified", ground="log")]}, "established in ZTL"),
    ("REFUTED", {"claim": "p", "rows": [row("p", "refuted", ground="log")]}, "refuted in ZTL"),
    ("EARNED IF STABLE", {"claim": "p | ~p", "rows": [row("p", "unverified")]}, "NOT earned in ZTL"),
    ("REFUTED IF STABLE", {"claim": "p & ~p", "rows": [row("p", "unverified")]}, "NOT refuted in ZTL"),
    ("ON CREDIT", {"claim": "x <= 10", "rows": [row("x", "unverified", value="5")]}, "NOT established"),
]
sent = []
real_llm = translator.llm
translator.llm = lambda msgs, cfg, temperature=0.2: sent.append(msgs) or "reply"
try:
    for disposition, doc, words in CASES:
        res = zfl.run(doc)
        line = translator.answer_line(res)
        ok(line.startswith(f"THE ANSWER ({disposition})") and words in line, f"{disposition}: {line!r}")
        translator.comment(doc, res, "en")
        ok(line in sent[-1][1]["content"], f"{disposition}: the model did not get the sentence")
finally:
    translator.llm = real_llm

# 2. Every disposition the examples reach has its words; where the passport refuses for good, the sentence is silent.
for e in zflexamples.EXAMPLES:
    res = zfl.run(e["doc"])
    rep = res.get("report") or {}
    d = (rep.get("judge") or {}).get("disposition") or (rep.get("numeric") or {}).get("disposition")
    kinds = {(v or {}).get("kind") for v in (rep.get("passport_rows") or {}).values()}
    ok(bool(translator.answer_line(res)) == bool(d and not kinds & {"PARADOX", "UNDERDETERMINED"}), f"{e.get('en')}: {d}")
ok(translator.answer_line({}) == "" and translator.answer_line(None) == "", "no report, no sentence")

# 3. An empty string is an empty answer: the chain moves on, and says so when nobody answered.
real_post, real_chain = providers._post, translator._chain
translator._chain = lambda cfg: [("groq", "a"), ("groq", "b")]
try:
    providers._post = lambda url, body, headers, wait=True: {
        "choices": [{"message": {"content": "  " if body["model"] == "a" else "spoken"}}]}
    ok(translator.llm([{"role": "user", "content": "?"}], {"provider": "groq", "key": "test"}) == "spoken", "the second model speaks")
    providers._post = lambda url, body, headers, wait=True: {"choices": [{"message": {"content": ""}}]}
    try:
        translator.llm([{"role": "user", "content": "?"}], {"provider": "groq", "key": "test"})
        ok(False, "silence passed for an answer")
    except translator.TranslatorError:
        ok(True, "refused")
finally:
    providers._post, translator._chain = real_post, real_chain

print(f"EXPLAINER GREEN: {OK} checks")
