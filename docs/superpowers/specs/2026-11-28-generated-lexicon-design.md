# Generated lexicon: design

Status: approved in discussion on 2026-11-28 and implemented the same day.
The section "Changes during implementation" at the end lists where the
implementation differs from this design.

## Goal

Add a second word validator that the server can use in place of the Hunspell
dictionary, and measure the two against each other before choosing one. The
second validator accepts exactly the forms in a flat list. That list is built
offline: Vabamorf generates every inflected form of every lemma in its own
lexicon. Hunspell stays the default and nothing about it changes.

The motivation is the way Hunspell decides what a word is. The player
dictionary accepts any concatenation of compound-flagged entries, so 200 of
200 random noun pairs validated in an experiment. The strict dictionary
accepts none of them, including real compounds the AI could play. The cloning
in `tools/patch_dictionary.py` also gives wrong paradigms: `maantee`, cloned
from `tee`, inherits 19 verb forms of *tegema* (maanteeb, maanteeme) and lacks
10 short plurals (maanteid, maanteil). A list generated from a lemma lexicon
accepts a compound only when the lexicon lists it, and inflects it from its
own paradigm.

The work is finished when these two conditions hold:

- `SCRABBLE_LEXICON=generated` starts a server whose humans and AI both
  validate against the generated list.
- `measurements/` holds the comparison counts, the corpus coverage and the
  reviewed sample sheets that the decision will rest on.

## Decisions already made

| Question | Decision |
| --- | --- |
| Lemma source | Vabamorf's public lexicon `dct/data/mrf/fs_lex` (no accounts or API keys) |
| Where the option lives | Offline tools plus the server-wide switch `SCRABBLE_LEXICON=hunspell\|generated`, default `hunspell` |
| Test texts | The Tartu corpus first; the tool accepts any folder of .txt files |
| Review format | CSV files as the source of truth, rendered as a page for reading |
| Clitics -gi and -ki | Build both variants behind a switch, include them by default, decide after measuring |
| Architecture | Build the list offline, serve it from a DAWG |

## Facts the design rests on

The lexicon file `fs_lex` comes from github.com/Filosoft/vabamorf under LGPL.
It is UTF-8, 3.8 MB and 73,831 lines, with 73,121 distinct lemmas. Of those,
24,643 are compounds, marked with `_`. The parts of speech include 39,682
nouns (S), 10,668 verbs (V), 8,195 adjectives (A), 5,331 adverbs (D) and
3,707 proper nouns (H).

Each line has a source tag, a number, `|`, and the lemma with markup. These
are real lines:

```text
lisa:0094|m<aan_t<ee!\S\.26+9!%ee>e[I%
lisa:0901|j<alg_p<al]l j<alg_p<al]li j<alg_pal]li!\S\.22^E^!
vvs:0093|t<ee!\S\.26!
vvsv:0093|tegele[MA tegel[DA!\V\.31!&&!\V\.27!
tesv:0902|tegema=h<akka[MA tegema=haka[TA!\V\.29!
```

The first token ends at a space, `!`, `(` or `[`. Removing `<`, `]`, `?`, `~`
and `^` from it gives the stem, and `_` marks a compound seam. A verb stem is
followed by `[MA`, so the lemma is the stem plus `ma`. The part of speech sits
between `\` characters. A `=` joins a verb to a particle and makes a phrase
of two words, which a Scrabble board cannot hold.

EstNLTK 1.7.5 provides `estnltk.vabamorf.morf.synthesize(lemma, form,
partofspeech, guess=False)`. It runs on Python 3.12 but has not been tested on
3.14, and it pulls in 55 packages. One call takes about 23 µs. It generates
complete paradigms: jalgpall 28 distinct forms, maantee 36, tegema 38. It also
inflects invented compounds such as *laudmaja*, so the lemma list is the only
gatekeeper.

The game uses three members of the validator: `is_valid_word`
(game/word_validator.py, game/ai_player.py), `strict` (server/app.py) and
`strict.dawg` (game/ai_player.py). `WordList` is constructed in one place,
`game/state.py:50`.

## Components

The build reaches the game in this order:

1. **`tools/fs_lex.py`**, a module in plain Python with no EstNLTK
   dependency. It parses one fs_lex line into a lemma, a part of speech and a
   compound marker, and returns nothing for lines that it excludes. It
   excludes proper nouns (H) and particle phrases (`=`). It also holds the
   clitic rule and the filters, so the normal test suite can test all three.
2. **`tools/build_wordlist.py`**, a uv script with PEP 723 inline metadata
   that pins Python 3.12 and `estnltk==1.7.5`.
   - It downloads fs_lex from a pinned commit of Filosoft/vabamorf into
     `dict/` and verifies its SHA-256.
   - It generates forms from a fixed set of form codes for each part of
     speech. Nouns and adjectives use the 29 case codes: `sg` and `pl` times
     14 cases, plus `adt`. Verbs use the verb codes, which must be checked
     against the Vabamorf documentation during implementation. Words that do
     not inflect keep only their lemma.
   - It applies the filters: the playable alphabet
     `abdefghijklmnoprstuvzõäöüšž`, 2 to 15 letters, at least one vowel, and
     `data/blocked_words.txt`.
   - It writes `dict/generated_forms.txt` without clitic forms, and
     `dict/generated_forms.json` with the fs_lex commit, the EstNLTK version
     and the counts by part of speech.
3. **`tools/build_dawg.py`** gains an option that reads the generated list
   instead of expanding the strict Hunspell dictionary. It writes
   `dict/dawg_generated.marshal`. With `--clitics`, which is the default for
   this input, it adds the -gi and -ki form of each base form. The clitic rule
   lives in `tools/fs_lex.py`, so the measurement tool can compare both
   variants without a second EstNLTK build.
4. **`GeneratedWordList`** in `wordlist.py`. Its `is_valid_word` is
   `dawg.is_word`. Its `strict` returns the object itself, because humans and
   the AI share one list. Its `dawg` returns that shared DAWG.
5. **`make_wordlist()`** in `wordlist.py` reads `SCRABBLE_LEXICON`. The
   value `hunspell`, or no value, gives `WordList`. The value `generated`
   gives `GeneratedWordList`. Any other value raises at startup and names the
   valid ones. `game/state.py:50` calls it instead of `WordList()`.

The clitic rule appends -ki after k, p, t, g, b, d, s, h, f, š, z and ž, and
-gi after every other letter. Implementation must verify this rule against the
52 rules of the Hunspell flag `a` before relying on it.

The Dockerfile and the deployed server stay unchanged, because they use the
default.

## Measurement tool

`tools/measure_lexicons.py` runs in the normal project environment with
spylls and without EstNLTK. It produces four measurements:

1. **A comparison with the strict Hunspell list.** It reuses the expansion in
   `build_dawg.py` to enumerate the 10.7 million strict forms. It counts the
   forms in both lists, the forms only the generated list holds, and the forms
   only Hunspell holds.
2. **A check of the generated-only forms against the player Hunspell
   dictionary.** This shows how many of them the player dictionary already
   accepts through compounding. Implementation times one spylls lookup first.
   If the full set would take more than about 10 minutes, the tool checks a
   sample of 20,000 forms with a fixed seed and reports the share.
3. **A compound probe.** It joins random pairs of fs_lex nouns and asks all
   three validators about each. It does the same for a sample of the 24,643
   real compounds in fs_lex.
4. **A corpus test.**
   - It reads a folder of .txt files, with an `--encoding` option, because the
     encoding of the Tartu files has not been checked.
   - It lowercases tokens and keeps those of 2 to 15 letters from the
     playable alphabet.
   - It skips capitalised tokens in the middle of a sentence as likely proper
     nouns.
   - It reports type coverage and token coverage for each validator, with and
     without clitics. Corpus words are nearly all real, so coverage measures
     how many real words each validator rejects.

The corpus is downloaded into `corpus/`, which is added to `.gitignore`. The
corpus is never committed, because its source page states no licence.

Each category of disagreement gets a CSV sheet in `measurements/` with 100
rows drawn with a fixed seed. The columns are `form`, `frequency` (in the
corpus), `hunspell_player`, `hunspell_strict`, `generated`, `verdict` and
`note`. A verdict is `word`, `non-word` or `unsure`. A rerun keeps the
verdicts already filled in, matched by form. The sheets and a `summary.md` are
committed, so the review is preserved. With 100 rows, a share computed from
the verdicts is precise to about ±10 percentage points at 95% confidence.
That separates 95% real words from 60%, but not 95% from 90%.

## Error handling

The build fails in four cases. In each one, continuing would produce a list
that looks valid but is silently wrong:

1. The SHA-256 of fs_lex differs from the pinned value. A changed upstream
   file would otherwise change the list without anyone noticing.
2. More than 1% of the fs_lex lines fail to parse. That means the format has
   changed, and the list would otherwise shrink without an error.
3. A known form is missing from the output. The script fixes about ten:
   jalgpalli, raudteed, maanteid, teeb, and others.
4. A corpus file fails to decode with the given encoding. The measurement
   tool names the file instead of dropping the bytes it cannot decode.

Lemmas for which Vabamorf generates nothing are not an error. The build counts
them by part of speech in the metadata file.

At runtime the behaviour follows the design rule in CLAUDE.md that a failed
dependency must not degrade into a plausible wrong answer. With
`SCRABBLE_LEXICON=generated` and no `dict/generated_forms.txt`, the server
fails at startup with `DictionaryUnavailableError`, and the message names the
two build commands. It never falls back to Hunspell. When the forms file
exists but the DAWG does not, `GeneratedWordList` builds the DAWG in about
30 seconds, as `StrictWordList` does today. That step needs only pure Python
and gives the same result as a prebuilt DAWG.

## Testing

The normal test suite cannot import EstNLTK, so the tests cover everything
around the generation, and the known-form check in the build covers the
generation itself.

- **`tests/test_fs_lex.py`** runs the parser on the real lines above and
  checks the exclusion of a proper noun and of a particle phrase. It also
  checks markup stripping, the clitic rule (raudteegi, kasski, jalgpalligi)
  and the filters.
- **`tests/test_generated_wordlist.py`** builds a DAWG of about 20 words in a
  temporary directory. It checks `is_valid_word`, that `strict` returns the
  object itself, and that a missing forms file raises
  `DictionaryUnavailableError`.
- **Factory tests** cover an unset variable, `generated` and an invalid
  value. They replace the word list classes with stubs, so no dictionary
  loads.
- **Tests of the measurement code** cover the set comparison, deterministic
  sampling, the merging of verdicts from an earlier run, and the tokeniser,
  including the rule for capitalised tokens.

## Out of scope

- An allowlist of extra lemmas for the generated list, the counterpart of
  `data/extra_words.txt`.
- A choice of lexicon for each room.
- Deploying the generated lexicon, and deciding whether to commit the list or
  build it in Docker.
- Fixing the `maantee` defect in the Hunspell path.

## Open risks

- The provenance of fs_lex and the meaning of its source tags (vvs, tes,
  lisa, sage) are unknown. The tags may mark entries of different reliability.
- The verb form codes have not been checked against the Vabamorf
  documentation yet.
- The EstNLTK build runs on Python 3.12 only. The project environment fails
  `uv sync` on Python 3.14 today, because pygame 2.5.2 has no wheel for it.
  That is a separate defect.

## Changes during implementation

- The clitic rule and the playability filter live in `tools/word_forms.py`
  instead of `tools/fs_lex.py`. Both builders and the measurement tool import
  them, and `tools/build_dawg.py` cannot import `tools/fs_lex.py` for them
  without a circular import.
- `parse_line` returns a list of entries, because some lines are tables of
  explicit forms: the negation verb (ei, ära, ärge), the pronoun iseenese,
  and lemmas known only from their genitive (mõlema, üksteise). With these,
  every line of fs_lex parses.
- The build runs as `python -m tools.build_wordlist` under
  `uv run --with estnltk==1.7.5` instead of as a PEP 723 script, because a
  script run by path cannot import the `tools` package.
- The corpus tokeniser counts a capitalised word at the start of a sentence
  only if the corpus also writes it in lowercase. Without this rule, names
  that mostly open sentences (Jüri, Tallinnas) dominated the rejected words.
- The clitics -gi and -ki stay out of the list since 26 December 2026. The
  design included them by default and postponed the decision. They made 2.3
  of the 5.5 million forms, the strong computer played about one in each
  game (*tümjadki*, *äiuski*), and Sõnaveeb does not know them. The switch is
  now `--clitics`. Words such as *keegi*, *midagi* and *isegi* stay, because
  the lexicon lists them as entries of their own. `data/clitic_words.txt`
  adds 48 such words that it lacks, among them the forms of *ükski*.
