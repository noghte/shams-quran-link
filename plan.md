# Extending Ganjoor couplet citations

Append a citation to an existing AI-written couplet meaning when the poetry supports a specific passage. For the Quran, append the surah name, ayah number, verbatim Uthmani Arabic, and Fooladvand's Persian translation. Keep the existing meaning intact.

**Shams baseline.** Of 3,783 candidates, source review supported 865. Upstream checks excluded 47 with human or unmarked commentary and nine with changed verse text. Commit `c781a99` contains 809 additions across 609 poems. The four OpenAI batches cost an estimated $20.05, excluding Jev and embeddings. [Reviewed candidates](pilot-output/citations/shams/reviewed.csv) · [Included citations](pilot-output/citations/shams/shams-citations.csv) · [Verification report](pilot-output/citations/shams/verification-report.json)

## Choose what to extend

| Change | Where to start |
|---|---|
| More Moulavi poems | For another collection in the same dataset revision, select its Ganjoor URL prefix or poem IDs from the existing [Moulavi candidates](pilot-output/citations/citations.csv). Reuse the screening and retrieval results. |
| Another poet or newly published poems | Pin the new input revision as needed. Set the poet slug, collection path or poem IDs in `filter_moulavi.py` before paid screening. Select `kind == "verse"` and key rows by `(poem_id, couplet_index)`, with a zero-based index. The Shams input used `armanj/ganjoor-commentary` at `de659ae49905e6f1beeb520d9b5ce8685b158ce0`. |
| Another translation or reference work | Start in `quran_retrieval.py`. Record the work, edition, translator, source URL and reuse terms. Cache the verbatim text by passage ID. A translation can share Quran verse IDs. For a different work, adapt the screening question, locator, verification prompt and citation format to that work. Test a known quotation, a plausible competing passage and a false match. |

Give each extension its own output directory. The current scripts hard-code Moulavi/Shams input paths, output paths and publication guards. Update those together, including the allowed path in both PR scripts. For overlapping runs, check existing citations by couplet, work, passage and edition before appending.

## Run and review

1. **Screen cheaply.** Match normalized Persian keywords in the existing meaning. Ask Jev about every remaining in-scope couplet and retain its positive decisions. Use `cite_moulavi.py` to shortlist passages by quotation, lexical search and embeddings, then challenge Jev's choice against similar passages.
2. **Audit before scaling.** Sample retained, disputed and abstained cases. Have a Persian reader label them blind to compare the cheap route with Batch. Use the cheaper route when the labels support an accuracy difference within two percentage points. The Shams audit measured model agreement. Independent accuracy remains unmeasured.
3. **Run Batch in two stages.** Use `enrich_shams.py` to build the queues. Start with `batch-audit.jsonl`. Submit it with `shams_batch.py <file> --submit` and collect it with `shams_batch.py <file>` using the saved job ID. Run `review_shams.py prepare audit`, then submit and collect `verify-audit.jsonl` the same way. Inspect the audit before repeating the sequence with `review` for the remaining unresolved cases.
4. **Review the evidence.** Batch identification omits Jev's shortlist. Source verification requires a supporting span in the poetry and checks the proposed passage against the edition text, translation and competing passages. Run `review_shams.py reconcile audit review` to write every decision. Review supported additions beside the original meanings and retain ambiguous cases in the review CSV.
5. **Verify the patch.** From a clean upstream base, use `prepare_shams_pr.py` to generate the citation CSV and patch. Require matching poem ID, URL, ordered hemistichs and exact AI-prefixed summary. Skip human, unmarked or changed entries. Apply the patch in that checkout and run `verify_shams_pr.py` from the pipeline directory. Confirm every quotation matches its edition and every edit appends to `Verses[].CoupletSummary`. Include counts, examples and source credits in the PR. [Shams PR description](pilot-output/citations/shams/PR-DESCRIPTION.md)
