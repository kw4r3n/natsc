# Public corpus snapshot

These are fixed Tatoeba sentence snapshots retrieved on 2026-10-28. The English/French compressed **CC0** exports are unchanged:

| File | Official source | SHA-256 |
| --- | --- | --- |
| `eng_sentences_CC0.tsv.bz2` | [English CC0 export](https://downloads.tatoeba.org/exports/per_language/eng/eng_sentences_CC0.tsv.bz2) | `a144a0c52f8be13bee7cc30eb109eb5836803f22128a8ef8376c1ca5c6c5cf8a` |
| `fra_sentences_CC0.tsv.bz2` | [French CC0 export](https://downloads.tatoeba.org/exports/per_language/fra/fra_sentences_CC0.tsv.bz2) | `cf4509f2f3fd542222be2cf085d0d814ce3f9405263c5746bcc965d7e83dfd08` |

Sentence authors are Tatoeba contributors. This subset uses [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/); it is distinct from the default CC BY corpus. See [Tatoeba's CC0 contribution documentation](https://en.wiki.tatoeba.org/articles/show/cc0-contributions). Rows retain their original sentence IDs and modification dates.

The snapshot is included because the official export URLs are updated; the lexical model build checks these hashes rather than silently accepting a changed training set. No private typing data is included.

German and Hungarian use **CC BY 2.0 FR**, not CC0. Each file below contains the first 50,000 rows with a named owner from the official detailed export, in export order. All six columns, including original text, sentence IDs and usernames, are unchanged; selection and recompression are the only changes. Full upstream archive hashes and selection metadata are in [de-hu-selection.json](de-hu-selection.json).

| File | Official source | SHA-256 |
| --- | --- | --- |
| `deu_sentences_detailed_50k.tsv.bz2` | [German detailed export](https://downloads.tatoeba.org/exports/per_language/deu/deu_sentences_detailed.tsv.bz2) | `2a331169b01e8d1a7d22aa0573f9276735a1af76e479ba268420115b37b777ac` |
| `hun_sentences_detailed_50k.tsv.bz2` | [Hungarian detailed export](https://downloads.tatoeba.org/exports/per_language/hun/hun_sentences_detailed.tsv.bz2) | `efa91faeb41463957206d4d7d61211b048aa550ee8e6f68c4e903f13f7fda64e` |

Attribution: Tatoeba sentence corpus, by the Tatoeba contributors named in column 4. [CC BY 2.0 FR](https://creativecommons.org/licenses/by/2.0/fr/); individual sentence pages are `https://tatoeba.org/en/sentences/show/<column-1-ID>`. The builder produces complete author lists in `README_corpus_de.txt` and `README_corpus_hu.txt`, which accompany the generated models. Model derivation normalizes text, tokenizes, deduplicates and counts words/n-grams; no warranty is provided. German CC0 had only 46 rows and Hungarian CC0 had 1 row at retrieval, so those subsets were not used.
