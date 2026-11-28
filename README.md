# Quran references in Ganjoor poetry

This project finds Quranic quotations and allusions in Moulavi's poetry on Ganjoor. For the Divan-e Shams, it produced a verified patch that appends citations to AI-written couplet meanings. Each citation gives the surah, ayah, Arabic text, and Fooladvand's Persian translation.

## Repository map

| Path | Contents |
| --- | --- |
| `pilot.py` | Four-couplet trial with manual approval before export. |
| `moulavi_couplets.csv` | Moulavi couplets selected for citation screening and retrieval. |
| `pilot-output/` | Cached Quran editions, screening decisions, and batch results. |
| [Shams results](pilot-output/citations/shams/) | Review decisions in `reviewed.csv`, the 809 included citations in `shams-citations.csv`, the patch, and its verification report. |
| [Citation explorer](shams-quran-graph.html) · [Network view](shams-network.html) | Open locally to explore the cited verses and their connections across 609 poems. |

## Citation workflow

1. **Screen and retrieve.** `filter_moulavi.py` selects candidates from a pinned Ganjoor commentary dataset using Persian keywords and Jev. `cite_moulavi.py` uses `quran_retrieval.py` to shortlist matching ayahs.
2. **Review the evidence.** `enrich_shams.py` selects Shams candidates. `shams_batch.py` and `review_shams.py` run an audit, then review the remaining queue. Verification checks the words of the couplet against the proposed ayah and competing passages.
3. **Build and verify the patch.** `prepare_shams_pr.py` checks the poem text and AI-written meaning against a clean upstream checkout. After applying the patch there, run `verify_shams_pr.py` to check each edit and quotation.

For batch commands and instructions on extending the pipeline, see the [citation guide](plan.md). For phrase-level تلمیح annotations, follow the [manual submission and moderation guide](talmih_plan.md).
