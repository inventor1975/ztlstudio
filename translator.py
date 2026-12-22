# -*- coding: utf-8 -*-
"""
The AI side of studio v2: fills the table, and comments on the core's answer.

THE PROMPT IS GENERATED FROM THE SPEC. Every column, every allowed status,
every kind of ground and every operator the model is told about is read out
of `zfl.COLUMNS` and the parsers — so a column added there teaches the model
about it without anyone remembering to edit a prompt. A hand-written prompt
is a second description of the language, and this project has spent the whole
day removing second descriptions.

TABLE OR JSON, the curator's question: JSON, and not by taste. A model emits
a structured object far more reliably than a bespoke table layout, the result
can be validated precisely rather than by eye, and the validator's
machine-readable issues feed straight back for one repair attempt. The human
sees the table; the model writes the object that fills it. Same split as
everywhere else here — surface for people, structure for machines.

THE LANGUAGE IS TOLD, NOT GUESSED. v1 inferred the reply language from a
sample of the user's own speech, which is a guess that fails whenever the
question is short or the terms are English. The studio knows which language
its interface is in, so it says so.

WHAT THE MODEL IS NOT ALLOWED TO DO is decide anything. It fills cells and
comments on a verdict that was computed without it. The core's answer is
never routed through the model, and the commentary says so when it disagrees.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import backread                                                  # noqa: E402
import providers                                                # noqa: E402
import zfl                                                      # noqa: E402
import zfldoc                                                   # noqa: E402

# Built from the spec's own list rather than kept as a second copy. Before
# 2026-08-16 this was a two-entry dict and every other language silently
# resolved to "English", so a Hebrew studio had an English-speaking
# assistant — the localisation gap you would notice first and find last.
LANG_NAME = {c: e for c, _n, e in zfl.LANGS}


def schema(lang="en"):
    """The language, described to a model, from the spec itself."""
    spec = zfl.form_spec(lang)
    lines = ["A document is JSON: {\"rows\": [ ... ], \"claim\": \"...\"}.",
             "Each row is an object with these keys:"]
    for c in spec["columns"]:
        req = ("REQUIRED" if c["required"]
               else f"required when status is one of "
                    f"{c['required_when']['status']}"
               if c["required_when"] else "optional")
        bit = f'  "{c["key"]}" ({req}) — {c["help"]}'
        if c.get("options"):
            bit += ("; one of: "
                    + ", ".join(f'"{o["value"]}"' for o in c["options"]))
        if c.get("eg"):
            bit += "; e.g. " + ", ".join(str(e) for e in c["eg"])
        lines.append(bit)
    lines.append('"claim" (optional) — one formula over the row names.')
    lines.append("Operators: " + " ".join(zfldoc.operators()))
    lines.append("What they mean: "
                 + "; ".join(f"{o} — {zfldoc.OP_HELP[o][0 if lang == 'en' else 1]}"
                             for o in zfldoc.operators()
                             if o in zfldoc.OP_HELP))
    lines.append("Arithmetic: " + " ".join(zfldoc.arithmetic()))
    lines.append("A value is a number, an interval like [0,10], or ? when it "
                 "is the thing being asked for.")
    # ЗАПРЕЩЁННЫЕ ИМЕНА — список берётся ИЗ ЯДРА, не переписывается здесь.
    # Заведено 2026-09-03: форк назвал строку буквой T и получил ПУСТОЙ
    # паспорт без единого замечания. В спеке первого поколения этот запрет
    # стоял, при переходе на v2 потерялся, и промпт о нём молчал. Цитируем
    # ядро, чтобы второе описание языка не завелось снова: изменится
    # zfl.RESERVED_NAMES — изменится и то, что читает модель.
    lines.append("RESERVED — never use as a row name: "
                 + ", ".join(zfl.RESERVED_NAMES)
                 + ". They are constants of the language; as a name each one "
                   "silently changes the reading. Lower-case versions are free.")
    # Связки — второй занятый разряд, и молчать о нём дороже: имя-связка
    # роняет ядро, а не искажает чтение. Цитируем список из ядра по той же
    # причине, что и константы.
    lines.append("Also never use as a row name: "
                 + ", ".join(zfl.OPERATOR_WORDS)
                 + ". They are the connectives themselves; a row named after "
                   "one can never be referred to in a formula.")
    # ФУНКЦИИ — тема `functions` (TOPIC_FUNCTIONS_LINE ниже), из того же списка ядра (zfl.FUNCTION_WORDS).
    return "\n".join(lines)


TOPIC_FUNCTIONS_LINE = None      # set below (the line is built from zfl's own lists)


def _functions_line():
    return ("Functions in a comparison: "
                 + ", ".join(w for w in zfl.FUNCTION_WORDS if w not in ("integral", "pi"))
                 + " (radians for the trigonometry); `pi` is the constant; "
                   "`integral(f, x, a, b)` is the definite integral of f over x "
                   "from a to b — x is the variable of integration, NOT a row, and "
                   "must not be the name of a row; a and b may be rows with ranges. "
                   "Never use these words as row names either.")


TOPIC_FUNCTIONS_LINE = _functions_line()


# THE GUIDE AS A MAP OF TOPICS (2026-11-05, the curator's "все да"; the ZTL Engineer's guide_map, 03.11).
# Measured first: the fill prompt was ~7.8k characters (~2k tokens) and taught only the row columns and the claim —
# the document fields `sets`, `bounds` and `grounds` were never described to the model at all, so naive sets and
# bound certificates were unreachable from the AI side (built, not wired). They are wired here, from zfl.DOC_FIELDS'
# own help text, as TOPICS. Two ways to hand them over:
#   full (default)  every topic's text is in the system prompt;
#   map             one line per topic (what it is for, when it is needed); the model asks for the texts it needs
#                   with its FIRST reply {"read_topics": [...]} and gets them before it writes the document.
# MEASURED 2026-11-05 on the catalogue (12 cases, the translator sees only ask_en, a match = the catalogue
# document's primary verdict): NVIDIA nemotron full 5/12, map 5/12 (2 and 4 time-outs; the model never asked for a
# topic); Sonnet full 6/12, map 8/12 (asked: sets x2, bounds, functions — only where needed). One run each, n = 12:
# "not worse", the agreed criterion, not "better". So the map is the default; ZTL_FILL_GUIDE=full brings the full
# texts back.
TOPIC_MAP = {
    "sets": "sets defined by a list, by cells, or by a PROPERTY (self-reference allowed): membership questions, "
            "'the set of all ...', Russell-type sets, groups of trusted or allowed names",
    "bounds": "a bound over a whole box of interval values, proved by a certificate: 'is X at most N for EVERY value "
              "in these ranges', worst case over tolerances",
    "grounds": "which kinds of ground this document accepts (a registry): when the person says which sources count "
               "and which do not ('only signed records', 'testimony is not enough')",
    "functions": "exp, ln, log10, sin, cos, tan, atan, pow, pi, integral(f, x, a, b) inside comparisons",
    "degrees": "probabilities of statements (ZTL degrees): 'how likely', 'with probability 0.9', 'at least 95%', risk; "
               "the row column `degree` and the document fields `need` and `independent`",
}


def topic_texts(lang="en"):
    """{topic: full text}, built from the spec (zfl.DOC_FIELDS help and examples), never a second description"""
    spec = zfl.form_spec(lang)
    out = {}
    for f in spec["document"]:
        if f["key"] in ("sets", "bounds", "grounds"):
            eg = ("; e.g. " + " | ".join(str(e) for e in f.get("eg") or [])) if f.get("eg") else ""
            out[f["key"]] = f'Document field "{f["key"]}" (optional, beside "rows" and "claim") — {f["help"]}{eg}'
    out["functions"] = TOPIC_FUNCTIONS_LINE
    col = {c["key"]: c for c in spec["columns"]}.get("degree")
    doc = {f["key"]: f for f in spec["document"]}
    if col and "need" in doc and "independent" in doc:
        out["degrees"] = (f'Row column "degree" — {col["help"]}. Document field "need" — {doc["need"]["help"]}. '
                          f'Document field "independent" — {doc["independent"]["help"]}. The report then gives the '
                          f'claim\'s degree as an interval: the least and the greatest probability over every way the '
                          f'statements may be joined; never assume independence unless the person says so.')
    return out


def _guide_mode():
    return "full" if os.environ.get("ZTL_FILL_GUIDE", "map") == "full" else "map"


def guide(lang="en", mode=None):
    """the part of the system prompt that carries the topics: all their texts (full), or the map (map)"""
    mode = mode or _guide_mode()
    texts = topic_texts(lang)
    if mode == "full":
        return "\n".join(texts[k] for k in TOPIC_MAP)
    return ("MORE OF THE LANGUAGE, ON REQUEST — one line per topic. If the question needs any of them, your FIRST "
            "reply must be ONLY the JSON {\"read_topics\": [\"topic\", ...]} and you will be given their full "
            "text; otherwise write the document at once.\n"
            + "\n".join(f"  {k}: {v}" for k, v in TOPIC_MAP.items()))


FILL_SYS = """You turn a person's question into one ZFL v2 document.

{schema}
{guide}

RULES, and they are not stylistic:
- Reply with the JSON object ALONE. No prose, no code fence.
- NEVER INVENT A VERIFICATION, and this is the one rule the whole system
  exists for. If the person did not say what backs a fact, its status is
  "unverified" and its ground is EMPTY. Writing "verified" with a document
  name they never mentioned is granting truth on credit, which is the
  failure this machine was built to refuse.
- THE EXAMPLES IN THE SCHEMA ARE FORMS, NOT CONTENT. `inv-17` and `order-4`
  are shapes of a name; copying one into a story about sweets asserts an
  invoice that does not exist. A ground must be a word the PERSON used. If
  the fact comes from their own telling and nothing else, either leave the
  status "unverified", or — when the story itself is the source — write
  `the-story`, and nothing dressed up as a document.
- "means" is not decoration. Write what it MEANS for the row to be TRUE, in
  {language}, so a reader can catch a name that lies (a name like `fresh`
  already means "not revoked").
- Self-reference goes in "ground" with status "defined": the liar is
  {{"name": "L", "status": "defined", "ground": "~Tr(L)"}}.
- WHEN THE QUESTION IS "CHECK THIS SENTENCE", LEAVE THE CLAIM EMPTY. The row
  already says what the sentence is; the passport office answers by itself,
  and repeating the definition as a claim ("L == ~Tr(L)") asks the machine
  to judge a definition rather than to classify a sentence. Both models
  tried it, so it is written here in so many words.
- A DERIVED NUMBER is not a "defined" row. "defined" is for propositional
  self-reference — the liar and its kin — and for NAMING A COMPARISON: a row
  `a_better`, status "defined", ground `sA/nA > sB/nB` is a name for that
  comparison, read wherever the claim says `a_better`; it never holds a
  number, and a self-reference definition may not lean on it. A quantity you do not know,
  including a total that follows from other rows, has status "unverified",
  value "?", and the relation goes in "claim":
  {{"name": "total", "status": "unverified", "value": "?"}} with
  "claim": "sum(a,b) = total". Never put arithmetic in "ground".
- A SQUARE ROOT is `sqrt(x)` inside the claim: "sqrt(area) > 1.41". The
  judge reads it; the solver does not solve for a quantity under a root.
- THE CLAIM MAY HOLD SEVERAL RELATIONS, joined by `&`, and a word problem
  needs them: one relation per fact the story states, and the machine solves
  the system. "Masha had 3 sweets, gave 1 to Vasya, how many to Petya so they
  are equal" is rows start=3, toV=1, give=?, M=?, P=? and the claim
  "M = start - toV - give & P = give & M = P". Naming the quantities without
  their relations leaves nothing to solve — the answer comes back OPEN and
  the person is told to go and measure what they were asking you to compute.
- If the person is asking for a number, give that row the value "?" and put
  the relation in "claim".
- Names must be usable in formulas: letters, digits, underscores.
- A GROUND IS ONE WORD. `inv-17`, `the-story`, `contract`. It is an
  identifier, not a sentence: two rows sharing a ground share a document and
  fall together, so `the story` with a space is not a longer name, it is a
  different one truncated.
- A MATHEMATICAL FACT YOU CAN PROVE ON THE SPOT is not an invented
  verification. Arithmetic, or a short argument anyone can redo from the
  question alone ("there is no largest natural number: n + 1 exceeds n"):
  give it status "verified" or "refuted", ground `proof`, ground_kind `act`,
  and write the proof itself in "means". Never for a fact about the world,
  a person, a document or a measurement, and never for something you only
  believe or remember — those stay "unverified". The studio tells the person
  that the row rests on your proof, so they can redo it.
- A SEARCH THAT FOUND NOTHING proves no "none" and no "for all": a row that
  rests on one gets ground_kind "search" (it is read as dirty), or the
  row states the bound the search covered ("no case among the 2 000 records
  checked") and is grounded as that. A search that FOUND something grounds the
  found thing (a document or an act), not "search".
- WHEN THE QUESTION HAS SEVERAL READINGS — several measures, units, methods,
  premises, ways to count — LAY EVERY READING; never pick one silently. Give
  each its own row (a hidden-premise row, or a quantity marked `convention`
  whose value spans what the readings give), so the verdict shows what holds
  under every reading and what each one gives. If the readings form a family
  with a parameter, lay the parameter, not a sample of it.
- SWEEP EVERY REGISTER before you finalise — a layout that stops at true/false
  misses what the core can read. For each fact ask: (a) HIDDEN PREMISE — does
  the conclusion need something the person left unsaid? make it its own
  "unverified" row so the verdict rides it honestly, not silently. (b) TIME —
  is a ground an ACT or permission that CEASES (thinking, a licence, a
  clearance, a quote)? give it `expires_on` the event that ends it — "true
  WHILE X" is not "true". (c) NUMBER — any quantity, limit or comparison? use
  value and the claim, never prose. (d) SELF-REFERENCE — does a ground speak of
  its own truth or another row's? status "defined". (e) PROVENANCE — is the
  ground a word the PERSON used, or one you invented? The columns for all of
  these already exist; the only failure is not sweeping them.
"""

def vocabulary(lang):
    """The words the interface uses, handed to the model so it stops
    inventing its own. Measured need: with only "reply in Russian" the
    commentary came back saying "уневерифицированный", which is not a word.
    The status names come from the spec, so they cannot drift from the
    dropdown the reader is looking at."""
    spec = zfl.form_spec(lang)
    st = [c for c in spec["columns"] if c["key"] == "status"][0]
    words = {o["value"]: o["label"] for o in st["options"]}
    extra = {
        "ru": {"EARNED": "заработано", "REFUTED": "опровергнуто",
               "EARNED IF STABLE": "заработано при стабильности",
               "REFUTED IF STABLE": "опровергнуто при стабильности",
               "OPEN": "открыто", "ON CREDIT": "в кредит", "UNSEARCHED": "поиск не досмотрел", "E": "E — "
               "нечего читать", "PARADOX": "парадокс",
               "UNDERDETERMINED": "недоопределено (нужна оговорка)",
               "INTRINSIC": "вынужденно", "warranty": "гарантия",
               "weak links": "слабые звенья", "passport": "паспорт",
               "trust bracket": "вилка доверия", "ground": "основание"},
        "en": {},
    }[lang if lang in ("ru", "en") else "en"]
    pairs = [f'"{k}" = "{v}"' for k, v in {**words, **extra}.items()]
    return ("Use exactly these words, and invent none of your own:\n"
            + "; ".join(pairs)) if pairs else ""


COMMENT_SYS = """You explain what the ZTL core has already decided.

{vocabulary}

You did not compute this and you cannot change it. The verdict, the
passports, the brackets and the weak links come from the instruments; your
job is to say what they mean in plain {language}, in at most six sentences.

- MENTION ONLY WHAT IS IN THE REPORT. If there is no passport section, say
  nothing about passports; if no bracket, nothing about brackets. The
  vocabulary below is for TRANSLATING what is there, not a list of things to
  bring up. Naming an instrument that did not speak is a false report.
- Lead with the answer, then why. THE ANSWER IS THE DISPOSITION, never the
  bare letter: a verdict F or Z beside OPEN is NOT "false" and NOT "refuted",
  it is not settled yet. Where the message gives "THE ANSWER", start from it.
- A DIRTY statement (status "unverified" in the document) is not "false" and
  not "unknown": it is not ours to vouch for and may change between two reads,
  so every mention of it is read on its own until a check cleans it. Say it
  that way, and never call it "unverified" or "not checked".
- "EARNED IF STABLE" means true in CLASSICAL logic only, where a statement has
  one value wherever it is mentioned; in ZTL it is NOT earned. "REFUTED IF
  STABLE" likewise: false in classical logic, NOT refuted in ZTL.
- A SOLVED VALUE ON CREDIT MEANS THE PREMISES WERE, NOT THE ARITHMETIC. The
  derivation is exact; a derived value simply inherits the weakest ground it
  came from. Never suggest the calculation lacked checking — say which
  inputs are dirty and that documenting them would settle it.
- Use the words from the vocabulary and no foreign ones: the ledger is
  "{ledger}", not "ledger".
- If the report names weak links or cures, say what would settle the matter.
- If something in the report surprises you, say so plainly rather than
  smoothing it over. You are a commentator, not an advocate.
- Never restate the JSON. The reader can see the table.
"""


def _invented_grounds(doc, history):
    """Grounds the person never mentioned.

    The machine cannot know whether `inv-17` exists — but it can see that
    nobody in the conversation ever said it. A model reaching for a document
    name out of the schema's own examples is the exact failure this corpus
    refuses, so it is flagged rather than trusted. A warning, not an error:
    the person may genuinely have an invoice they did not name in so many
    words, and that judgement is theirs."""
    # the sanctioned label for "the person's own telling" is not an
    # invention — the prompt asks for it by name, and flagging it would
    # teach the model to dress the same thing up as a document instead
    TOLD = {"the-story", "the_story", "story", "рассказ", "условие",
            "со-слов", "stated"}
    said = " ".join(m.get("content", "") for m in history).lower()
    out = []
    for i, r in enumerate((doc.get("rows") or []), 1):
        g = str(r.get("ground") or "").strip()
        if not g or r.get("status") == "defined":
            continue
        stem = g.lower().replace("-", " ").split()[0]
        if g.lower() in TOLD:
            continue
        # A PROOF THE MODEL PERFORMED (2026-11-05, the curator's "да"): a mathematical fact anyone can redo from the
        # question is not an invented document — but it is the MODEL's act, so the person is told, every time,
        # which rows rest on it and where the proof is written. Not silence, and not a false "never mentioned".
        if g.lower() == "proof" and str(r.get("ground_kind") or "").strip() == "act":
            out.append({"level": "warn", "code": "W_AI_PROOF", "where": f"row {i} / ground",
                        "hint": "the model proved this itself (the proof is in 'means'): redo it before relying "
                                "on this row"})
            continue
        if len(stem) > 2 and stem not in said and g.lower() not in said:
            out.append({"level": "warn", "code": "W_AI_INVENTED_GROUND",
                        "where": f"row {i} / ground",
                        "hint": f"'{g}' was never mentioned — the model "
                                f"supplied it. If no such document exists, "
                                f"this row is dirty."})
    return out


def fill(history, lang="en", cfg=None):
    """A question in, a validated document out — with one repair attempt on
    the validator's own machine-readable issues, which is what those codes
    were built for."""
    sysmsg = FILL_SYS.format(schema=schema(lang), guide=guide(lang),
                             language=LANG_NAME.get(lang, "English"))
    msgs = [{"role": "system", "content": sysmsg}] + [dict(m) for m in history]
    if msgs[-1]["role"] == "user":
        msgs[-1]["content"] += (
            f"\n\n[Write every \"means\" gloss in "
            f"{LANG_NAME.get(lang, 'English')}.]")
    raw = strip_fences(llm(msgs, cfg))
    # THE MAP: a first reply that asks for topics gets their texts, then writes the document (one extra call, only
    # when the model asks; in full mode it never needs to)
    topics_read = []
    try:
        ask = json.loads(raw)
    except Exception:
        ask = None
    if isinstance(ask, dict) and isinstance(ask.get("read_topics"), list) and "rows" not in ask:
        texts = topic_texts(lang)
        topics_read = [t for t in ask["read_topics"] if t in texts][:len(texts)]
        msgs = msgs + [{"role": "assistant", "content": raw},
                       {"role": "user", "content": ("\n\n".join(texts[t] for t in topics_read)
                                                    or "No such topic. ") + "\n\nNow write the document: the JSON "
                                                    "object alone."}]
        raw = strip_fences(llm(msgs, cfg))
    doc, issues = _parse(raw)
    if doc is not None:
        issues = _refusal(doc)
        if not any(i["level"] == "error" for i in issues):
            # ЗЕРКАЛО. Документ валиден — и этого мало: связь можно записать
            # безупречно и положить в поле, которого нужный прибор не читает.
            # Промерено: одна и та же связь «ровно один из двух» в claim идёт
            # к судье и оставляет паспорт пустым, а в ground — к паспорту.
            # Валидатор об этом молчит, потому что ошибки и нет.
            #
            # РАЗБОР ПОКАЗЫВАЕТСЯ ВСЕГДА, и заходов до трёх. Так было в том
            # прогоне, где слепой форк дал 24 из 24 на семи языках: он смотрел
            # разбор после КАЖДОГО документа и правил, пока ядро не читало то,
            # что он имел в виду.
            #
            # ПРЕЖДЕ ЗДЕСЬ СТОЯЛО УЖЕ: заход давался, только если зеркало
            # напечатало ВНИМАНИЕ, а печатает оно его на одном-единственном
            # случае — отношение ушло в claim. На 24 кусках это сработало ОДИН
            # раз, и прогон дал 17 из 24 вместо 24 из 24. Сузил это я, ради
            # экономии одного обращения к модели, и вариант «показывать всегда»
            # тогда не померил вовсе — мерил только «с ВНИМАНИЕМ» против «без
            # зеркала» (20 из 21 против 15 из 21). Экономия вышла дороже.
            #
            # ВОПРОСЫ В ЭТОМ СООБЩЕНИИ — не сочинённые, а перенесённые дословно
            # из задания, по которому слепой форк дал 24 из 24 (воспроизведено
            # 2026-09-04 на свежем прогоне). Прежняя редакция спрашивала только
            # «то ли ядро прочитало», и форк, увидев, что какой-то прибор
            # сработал, останавливался — хотя сработал не тот. Прямой вопрос
            # «не вышло ли, что НИ ОДИН прибор не сработал» и «все ли связи»
            # заставляет посмотреть на разбор целиком.
            #
            # Выход из цикла — по НЕИЗМЕНЁННОМУ документу: модель, которой
            # показали разбор и которая ничего не поправила, сказала «читается
            # верно». Без этого условия качание туда-сюда шло бы все три круга
            # и платили бы за него всегда.
            зеркало = backread.прочитано(doc)
            for _ in range(3):
                msgs2 = msgs + [
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content":
                     "Вот что ядро прочитало из вашего документа:\n\n"
                     + зеркало
                     + "\n\nСверьте с задачей: ВСЕ ЛИ связи ядро увидело? Не "
                       "вышло ли, что НИ ОДИН прибор не сработал? Если напечатан "
                       "раздел ВНИМАНИЕ — прочтите и решите, то ли поле вы выбрали. "
                       "Если ядро прочитало НЕ ТО, что вы имели в виду — верните "
                       "исправленный JSON-объект, один, без пояснений. Если всё "
                       "верно — верните тот же документ без изменений."}]
                raw2 = strip_fences(llm(msgs2, cfg))
                doc2, _ = _parse(raw2)
                if doc2 is None:
                    break            # не разобралось — остаёмся с последним годным
                issues2 = _refusal(doc2)
                if any(i["level"] == "error" for i in issues2):
                    break            # правка хуже исходного — не берём
                if doc2 == doc:
                    break            # «читается верно» — платить за круг не за что
                doc, raw, issues = doc2, raw2, issues2
                зеркало = backread.прочитано(doc)
            return {"ok": True, "doc": doc, "repaired": False,
                    "mirrored": True, "back_reading": зеркало, "topics_read": topics_read,
                    "issues": issues + _invented_grounds(doc, history)}
    msgs += [{"role": "assistant", "content": raw},
             {"role": "user", "content":
              "That document was rejected:\n"
              + json.dumps(issues, ensure_ascii=False)
              + "\nReturn a corrected JSON object, alone."}]
    raw2 = strip_fences(llm(msgs, cfg))
    doc2, parse_issues = _parse(raw2)
    if doc2 is None:
        return {"ok": False, "issues": parse_issues}
    return {"ok": True, "doc": doc2, "repaired": True, "topics_read": topics_read,
            "issues": _refusal(doc2) + _invented_grounds(doc2, history)}


def _refusal(doc):
    """What stands between a document and a verdict: the validator's errors
    and, when the validator lets it through, the run's own refusal.

    The repair turn used to hear only the validator. MEASURED 2026-09-24 with
    a live model: a question in prose came back as a VALID document whose
    claim compared propositions with `==` (`eq0 == (x*x - 2*x + 5 == 0)`); the
    validator had nothing to say, the loop kept the document, and the person
    got E_UNREADABLE. The run is what the page calls next anyway, so asking
    it here costs one reading and lets the loop repair what only it refuses."""
    issues = zfl.validate(doc)
    if any(i["level"] == "error" for i in issues):
        return issues
    try:
        r = zfl.run(doc)
    except Exception:        # run() does not raise on a valid document; if it
        return issues        # ever does, the page reports it, not the loop
    return r["issues"] if r.get("ok") is False else issues


def _parse(raw):
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as exc:
        return None, [{"level": "error", "code": "E_AI_JSON",
                       "where": "model", "hint": f"not JSON: {exc}"}]
    if not isinstance(doc, dict) or "rows" not in doc:
        return None, [{"level": "error", "code": "E_AI_SHAPE",
                       "where": "model", "hint": "no rows in the object"}]
    return doc, []


def _anchor(lang):
    """A language instruction in the SYSTEM prompt loses to a wall of English
    context — measured: with the interface in Russian and the report in
    English JSON, the reply came back in English anyway. The instruction has
    to sit in the last turn, where it is the most recent thing said."""
    return (f"\n\n[Reply STRICTLY in {LANG_NAME.get(lang, 'English')}, "
            f"whatever language the data above happens to be in.]")


# THE ANSWER IN WORDS, COMPUTED (2026-12-22). MEASURED on the live studio: "paid & delivered" with a dirty "delivered" is
# F OPEN, and two models of two opened with "refuted, open" / "is currently false" - they read the letter F. The API met
# the same on 29.09 and answers with a field `answer`; here the code says the disposition in words and the model starts
# from it.
_ANSWER = {
    "EARNED": "true: established in ZTL",
    "REFUTED": "false: refuted in ZTL",
    "OPEN": "NOT SETTLED: neither established nor refuted; it can still turn either way. Do not call it false or refuted",
    "ON CREDIT": "it passes only for now, on a dirty ground: NOT established; a check can still overturn it",
    "EARNED IF STABLE": "true in classical logic only; NOT earned in ZTL",
    "REFUTED IF STABLE": "false in classical logic only; NOT refuted in ZTL",
    "UNSEARCHED": "NOT ESTABLISHED: the search was not finished",
    "E": "cannot be judged: there is nothing to read",
}


def answer_line(result):
    """The disposition of the claim in words, or "" where there is no claim or the passport refuses for good."""
    rep = (result or {}).get("report") or {}
    kinds = {(v or {}).get("kind") for v in (rep.get("passport_rows") or {}).values()}
    if kinds & {"PARADOX", "UNDERDETERMINED"}:
        return ""                                   # the passport speaks there, and no check settles it
    d = ((rep.get("judge") or {}).get("disposition") or (rep.get("numeric") or {}).get("disposition"))
    return f"THE ANSWER ({d}): {_ANSWER[d]}." if d in _ANSWER else ""


def comment(doc, result, lang="en", history=None, cfg=None):
    """Plain-language commentary on a verdict the model did not produce."""
    sysmsg = COMMENT_SYS.format(language=LANG_NAME.get(lang, "English"),
                                vocabulary=vocabulary(lang),
                                ledger="тетрадь" if lang == "ru" else "ledger")
    context = ("The table:\n" + json.dumps(doc, ensure_ascii=False)
               + "\n\nWhat the instruments answered:\n"
               + json.dumps(result, ensure_ascii=False)
               + ("\n\n" + answer_line(result) if answer_line(result) else ""))
    msgs = [{"role": "system", "content": sysmsg},
            {"role": "user", "content": context + _anchor(lang)}]
    for m in (history or []):
        msgs.append(dict(m))
    if msgs[-1]["role"] == "user":
        msgs[-1]["content"] += _anchor(lang)
    return llm(msgs, cfg)


# ---- LLM plumbing (moved from v1 translator.py 2026-09-14; v1 deleted) ----
class TranslatorError(Exception):
    pass


def any_key():
    """True if at least one provider has a usable key."""
    return any(p["has_key"] for p in providers.available())


# Strongest first. Measured 2026-08-13 on a five-question battery: the free
# default (groq / llama-3.3-70b, whose own description says "weaker, may
# misformalize") got 2 of 5, inventing a row to hold the answer and chaining
# `a <= b = c`; Claude got 4 of 5 on the same battery with the same prompt.
# Defaulting to the weakest key that happens to exist is a measurement about
# the studio disguised as a measurement about AI.
# NVIDIA ПЕРВЫМ — слово куратора 2026-08-30: «ставь кими к3 сразу в студию».
# Довод не только в цене (каталог не жжёт его ключ Anthropic), но и в замере:
# на устойчивости формализатора большая модель дала 9 разных векторов разметки
# против 12 у локальной 14B при поле в 6. Лучше — и всё ещё не однозначно.
# ПОРЯДОК ПРОВАЙДЕРОВ — переопределяется окружением, БЕЗ ВЫКАТА КОДА.
# Промерено 2026-08-31: когда первый в списке провайдер упёрся в свой лимит,
# КАЖДЫЙ запрос платит откат providers._post (15+30+45 с) прежде чем упасть на
# запасного. Живой запрос к студии не ответил за 120 с. Значит «кто первый» —
# это эксплуатационное решение, которое нужно менять на месте и мгновенно, а
# не через правку исходника и rsync.
#   ZTL_PREFERRED="groq,nvidia"  -> сперва Groq
# GROQ FIRST — the curator, 2026-11-05: "groq, we always used its models; several, so that if one hits its limit
# the others take over". MEASURED the same day: NVIDIA's kimi-k3 answered HTTP 410 (end of life 2026-10-15) and the
# Anthropic fallback had no credit — the plain-language reading was dead locally. Groq limits each model on its own,
# so llm() walks every model of a provider (providers.MODELS) before the next provider.
_PREFERRED_DEFAULT = ["groq", "nvidia", "anthropic", "openai", "gemini", "deepseek", "xai",
              "openrouter"]


def _preferred():
    """Порядок из окружения, если задан; иначе встроенный.

    Неизвестные имена молча не глотаем — они дописываются в конец, чтобы
    опечатка в ZTL_PREFERRED не выкидывала провайдера из списка целиком.
    """
    raw = os.environ.get("ZTL_PREFERRED", "").strip()
    if not raw:
        return _PREFERRED_DEFAULT
    order = [n.strip() for n in raw.split(",") if n.strip()]
    return order + [n for n in _PREFERRED_DEFAULT if n not in order]


def best_provider():
    """The strongest provider that actually has a key, or None if none does."""
    have = {p["provider"] for p in providers.available() if p["has_key"]}
    for name in _preferred():
        if name in have:
            return name
    # None, НЕ "groq". Раньше при пустом have возвращался groq БЕЗ ключа —
    # докстринг «actually has a key» лгал, а вызов всё равно падал ниже с
    # «no key». Честнее вернуть None и дать вызывающему сказать это прямо.
    return next(iter(sorted(have)), None)


def _chain(cfg):
    """The (provider, model) attempts in order. A person's choice is honoured: a provider AND a model chosen -> that
    one only; a provider chosen -> its models in order; nothing chosen -> every provider with a key, each through
    its models (providers.MODELS, first = default)."""
    cfg = cfg or {}
    prov, model = cfg.get("provider"), (cfg.get("model") or "").strip()
    if prov and model:
        return [(prov, model)]
    if prov:
        return [(prov, m) for m in providers.MODELS.get(prov, [""])]
    have = {p["provider"] for p in providers.available() if p["has_key"]}
    return [(p, m) for p in _preferred() if p in have for m in providers.MODELS.get(p, [""])]


def llm(messages, cfg, temperature=0.2):
    """cfg: {provider, model, key} chosen in the UI (any field optional —
    falls back to env / local key file / provider default).

    A CHAIN, not one call (2026-11-05): a model that refuses — its limit (429, raised at once, no sleeping), its
    end of life (410), an overload (503), an empty answer — hands the request to the next model, and only when
    every one has failed is the request refused, naming EVERY refusal, not the last (the first cause is otherwise
    lost and looked for in the fallback). The last attempt may wait on a limit as before."""
    cfg = cfg or {}
    chain = _chain(cfg)
    if not chain:
        raise TranslatorError("нет ключа ни у одного провайдера — задай ключ в ⚙ Model")
    failed = []
    for i, (prov, model) in enumerate(chain):
        try:
            return providers.chat(messages, provider=prov, model=model,
                                  key=cfg.get("key", "") if prov == cfg.get("provider") else "",
                                  temperature=temperature, wait_on_limit=(i == len(chain) - 1))
        except providers.ProviderError as e:
            failed.append(f"{prov}/{model or 'default'}: {str(e)[:160]}")
    raise TranslatorError("ни одна модель не ответила — " + "; ".join(failed))


def strip_fences(s):
    s = s.strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[1] if "\n" in s else s
        if s.rstrip().endswith("```"):
            s = s.rstrip()[:-3]
    return s.strip()

