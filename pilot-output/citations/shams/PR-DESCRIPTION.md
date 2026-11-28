## Summary

Append Quran citations to 809 existing AI-generated couplet meanings in 609 poems from Moulavi’s *Divan-e Shams*. Each appendix gives the surah name, ayah number, Arabic text, and Mohammad Mahdi Fooladvand’s Persian translation.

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

- 865 couplet citations passed source-grounded model review. The patch includes the 809 that matched the upstream poem ID, URL, ordered hemistichs, and exact AI-prefixed meaning.
- Upstream reconciliation excluded 47 supported candidates with human or unmarked commentary and nine with a change in the verse text.
- Every changed file was parsed and compared with its base revision. Every edit is an append to one `Verses[].CoupletSummary` field. The comparison covered all other JSON fields and every Arabic and Persian quotation.

## Text credits

Arabic from Al Quran Cloud’s `quran-uthmani` edition. Persian translation by Mohammad Mahdi Fooladvand (محمدمهدی فولادوند), edition `fa.fooladvand`. The appendix attributes each translation to فولادوند. [Al Quran Cloud credits](https://alquran.cloud/credits) · [Source terms](https://alquran.cloud/terms-and-conditions) · [Tanzil translation terms](https://tanzil.net/trans/)

The remaining editorial questions are whether the proposed allusions fit their couplets and whether the translation terms are suitable for Ganjoor’s redistribution.
