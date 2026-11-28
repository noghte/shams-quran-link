## Summary

Append Quran citations to 806 existing AI-generated couplet meanings in 608 poems from Moulavi’s *Divan-e Shams*. Each appendix gives the surah name, ayah number, Arabic text, and Mohammad Mahdi Fooladvand’s Persian translation.

The change follows the AI-commentary convention used in [PR #4](https://github.com/ganjoor/ganjoor-data/pull/4). Every edited `CoupletSummary` retains its previous text, including its `هوش مصنوعی: ` prefix. The contribution targets `poets/moulavi/shams/` at upstream revision `7d7beabc1edf`.

## Examples

| Ganjoor poem | Couplet, counted from 1 | Wording in the couplet | Surah and ayah |
|---|---:|---|---|
| [غزل 247](https://ganjoor.net/moulavi/shams/ghazalsh/sh247) | 1 | «سبح اسمه الاعلی» | 87:1 |
| [غزل 1509](https://ganjoor.net/moulavi/shams/ghazalsh/sh1509) | 12 | «که من نزدیک چون حبل الوریدم» | 50:16 |
| [غزل 1158](https://ganjoor.net/moulavi/shams/ghazalsh/sh1158) | 4 | «ثانی اثنین اذ هما فی الغار» | 9:40 |

## Selection and review

The candidate set contained 3,783 Shams couplets, selected by Persian keywords or Jev screening. Arabic quotation search, Persian lexical search, and multilingual embeddings supplied candidate passages. The OpenAI Batch review could identify an ayah outside the shortlist. A separate check compared each proposed reference with the poetry, the Arabic verse, the Persian translation, and parallel Quran passages. The appendix quotes the edition texts directly.

Of 61 previously unresolved cases in the 90-couplet audit, the source check supported 13 specific references. GPT independently returned the same references for the 29 earlier proposals in the audit. These counts measure model agreement. Citation accuracy still requires a comparison with independent human judgments.

## Change verification

- 862 couplet citations passed source-grounded model review. The patch includes the 806 that matched the upstream poem ID, URL, ordered hemistichs, and exact AI-prefixed meaning.
- Upstream reconciliation excluded 47 supported candidates with human or unmarked commentary and nine with a change in the verse text.
- A second, blind review (Claude Opus 5.5, given each couplet with a shuffled, unlabelled set of candidate ayahs) independently picked the cited ayah for 792 of the 809 citations; the remaining 17 are listed with reasons in `enrichment/review/`. It found one wrong reference, now corrected: ghazal 1948, couplet 5 quotes «وَلَا يُلَقَّىٰهَآ إِلَّا ٱلصَّٰبِرُونَ» verbatim from 28:80, not 41:35.
- Those 17 were then read again, not blind, by Claude Opus 5.5 and Claude Sonnet 5.5. Each model ruled independently and saw the whole poem and every ayah in question. Only the rulings both models agree on are applied:
  - **Removed, 3 links.** They take up nothing specific to the ayah: [غزل 151](https://ganjoor.net/moulavi/shams/ghazalsh/sh151) couplet 11 → 12:50, [غزل 507](https://ganjoor.net/moulavi/shams/ghazalsh/sh507) couplet 9 → 20:66, and [ترجیع 17](https://ganjoor.net/moulavi/shams/tarjeeat/sh17) couplet 34 → 89:3, where «طاق و جفت» is the Persian pair for odd and even.
  - **Extended, 2 couplets.** These take up two consecutive ayahs, and their appendix now quotes both: «ای موسی به کف چه داری / عصاست», 20:17 and 20:18 ([غزل 123](https://ganjoor.net/moulavi/shams/ghazalsh/sh123), couplet 12); «ذی المعارج … تعرج الملائکة و الروح», 70:3 and 70:4 ([غزل 1948](https://ganjoor.net/moulavi/shams/ghazalsh/sh1948), couplet 3).
  - **Unchanged, 6 links.** The two models disagree on them, so they are listed in `enrichment/review/REVIEW.md` for a human.
- The `quran-uthmani` edition prefixes ayah 1 of surahs 2–114 with the Basmala, which is not part of the ayah and is not in Fooladvand's translation. It is removed from the 59 quotations of an ayah 1.
- Every changed file was parsed and compared with its base revision. Every edit is an append to one `Verses[].CoupletSummary` field. The comparison covered all other JSON fields and every Arabic and Persian quotation.

## Text credits

Arabic from Al Quran Cloud’s `quran-uthmani` edition (with its Basmala prefix on ayah 1 removed). Persian translation by Mohammad Mahdi Fooladvand (محمدمهدی فولادوند), edition `fa.fooladvand`. The appendix attributes each translation to فولادوند. [Al Quran Cloud credits](https://alquran.cloud/credits) · [Source terms](https://alquran.cloud/terms-and-conditions) · [Tanzil translation terms](https://tanzil.net/trans/)

The remaining editorial questions are whether the proposed allusions fit their couplets and whether the translation terms are suitable for Ganjoor’s redistribution.
