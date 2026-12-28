# The word lists

The game can use one of two word lists. The variable `SCRABBLE_LEXICON` chooses between them.

| Value | Source | Used by |
|---|---|---|
| `hunspell` | the Estonian dictionary of LibreOffice | a fresh clone, the desktop game |
| `generated` | the lexicon of Vabamorf and the Estonian Wikipedia | the Docker image, the public server |

The default in the code stays `hunspell`, because a fresh clone lacks the generated files.

## Add or remove words

| File | Meaning | Applies to |
|---|---|---|
| `data/model_words.txt` | a missing word with a model: `laup kaup` means that *laup* inflects like *kaup*, and `fa -` that *fa* does not inflect | generated |
| `data/clitic_words.txt` | words with -gi or -ki that are words of their own, such as *ühtegi* | generated |
| `data/name_attributes.txt` | lowercase names that stay out, such as *moskva*; written by `tools/name_attributes.py` | generated |
| `data/citation_words.txt` | foreign words in their foreign spelling that stay out, such as *jazz* | generated |
| `data/extra_words.txt` | allowed words, with models for the inflection | Hunspell |
| `data/blocked_words.txt` | words that are never allowed | both |

After a change to the files of the generated list, build it again as described below.

## Build the generated list

EstNLTK is needed only for the build. All results go into `dict/`, which git ignores.

1. Generate the forms of the lexicon and of the model words, in `generated_forms.txt`:

   ```bash
   uv run --python 3.12 --isolated --no-dev --with estnltk==1.7.5 python -m tools.build_wordlist
   ```

2. Add the forms that Wikipedia attests, in `attested_forms.txt`:

   ```bash
   uv run --python 3.12 --isolated python -m tools.attested_compounds export
   ```

   This stage needs `corpus/etwiki/lemmas.tsv`. The docstring of the tool describes the earlier stages, which read the Wikipedia dump.

3. Build the word graph that the game loads:

   ```bash
   uv run python -m tools.build_dawg --source generated
   ```

4. Write down of which word each form can be a form, in `forms.marshal`. This takes about two minutes:

   ```bash
   uv run --python 3.12 --isolated --no-dev --with estnltk==1.7.5 python -m tools.build_forms
   ```

**Step 4 is easy to forget.** Without it the new words are allowed, but a tap on them shows no explanation, and Vormimäng does not count their forms. Nothing reports the difference.

For the server, copy `generated_forms.txt`, `generated_no_clitic.txt`, `attested_forms.txt` and `forms.marshal` into `dict/` of the checkout where `docker build` runs. The build stops when one of them is missing.

## Why a generated list

Hunspell was made to find spelling mistakes, and for a game it allows too much. It accepts any two words that can form a compound: in an experiment, all 200 random pairs of nouns passed. Its strict variant accepts no compound at all, not even a real one.

A missing word cannot be repaired well either. *Maantee*, copied from *tee*, also received forms of the verb *tegema*, such as *maanteeb*, and it lacked *maanteid*. Vabamorf knows the paradigm of each lemma, so its list has the right forms and only those.

## What the generated list holds

People and the computer play with the same words. These are decisions, and the tools carry them out:

- Every form that Vabamorf generates for the lemmas of its lexicon `fs_lex` is in the list.
- A compound is in the list if at least 3 articles of the Estonian Wikipedia use it. One article is enough for a regular derivation whose base is in the list, such as *kudeja*, *tantsimine*, *lilleke* or *jämedam*. A part before a hyphen does not count alone, because it can be no word: *koldnokk-soopart* is a duck, but no *koldnokk* exists.
- Forms with -gi and -ki are not in the list (*kasski*, *onadki*), unless they are words of their own, such as *keegi*. They made up 2.3 of 5.5 million forms, and the strong computer played about one in each game.
- Names are not in the list, not even those that `fs_lex` writes with a small letter, such as *moskva*.
- Citation words are not in the list. These are foreign words that keep their foreign spelling, such as *jazz*, *sushi* or *shot*. Sõnaveeb marks them as "tsitaatsõna". The Estonian forms *džäss*, *suši* and *šott* are in the list, and so are adapted loans such as *punk*. Vabamorf does not mark citation words, so the file holds only those that somebody found.

The Hunspell list accepts more compounds, and some of them nobody uses. Its computer player therefore leaves out compounds.

## Words that players miss

With `SCRABBLE_WORD_LOG=<file>` the server collects words that the list refused, that all players approved, or that a player challenged in a move of the computer. The file holds no names and no room codes.

The page `/admin` ranks the words that the list still lacks, and so does `python -m tools.refused_words <file>`. Put good words into `data/model_words.txt`, and challenged words that are wrong into `data/blocked_words.txt`.

## Measurements

The reports and the review sheets are in `measurements/`. Each tool in `tools/` tells in its first lines what it reads and writes.
