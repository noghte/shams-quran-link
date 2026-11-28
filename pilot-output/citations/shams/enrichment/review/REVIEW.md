# Accuracy review: Shams–Quran citations and AI annotations

Review date: 2026-11-27. Scope: the 809 reviewed citations in `shams-citations.csv`, the Quran text and Fooladvand translation they carry, and the Claude Opus 5.5 annotations (themes, figures, relation, strength, glosses, Persian labels).

## Method

1. **Deterministic audit** (`audit_shams_accuracy.py` → `deterministic.json`). Each row's Arabic, Persian, surah name, ayah number, appended Ganjoor meaning and verified span is checked against the cached alquran.cloud editions (Uthmani, Fooladvand). The couplet text is checked against the local Ganjoor snapshot.
2. **Blind citation review** (`review_opus.py blind` → `blind.jsonl`).
   - Opus 5.5 at high effort sees each cited couplet in its poem, with a shuffled, unlabelled set of candidate ayahs. The set holds the cited ayah, its neighbours, and whole-Quran lexical matches (including fused spellings such as انافتحنا).
   - The reviewer picks which candidates, if any, the couplet specifically draws on.
   - No prior labels or glosses are shown.
3. **Calibration** (`calib.jsonl`), using 50 known negatives.
   - **True ayah removed (20 cases):** no decoy was picked at medium or high confidence. In all 20, the reviewer named the missing ayah itself as "outside the candidates".
   - **Couplets the original pipeline rejected (30 cases):** 7 got a medium or high pick. Each is a defensible borderline allusion, e.g. Joseph cast into the well (12:10), «الله الغنی» (35:15). So the reviewer is, if anything, more lenient than the original review, and a link it does not confirm is a meaningful signal.
4. **Written-text fact check** (`written.jsonl`). The glosses, relation and strength are checked against the ayah and the couplet for factual errors only.
5. **Verse notes and labels** (`verses.jsonl`, `labels.json`). Under the strict rule, a figure counts only if the ayah itself narrates, addresses or names it. The Persian taxonomy labels are checked too.
6. **Manual check.** I verified every non-confirmed link against the edition text.

All 1,233 review calls were answered by `claude-opus-5-5`; the logs show no fallback model. Review cost was about $15.

## Results

### Quran text and translation
| Check | Result |
|---|---|
| Arabic = Uthmani edition; surah name; ayah number | 809 / 809 match |
| Persian = Fooladvand edition | 809 / 809 match |
| Appended meaning (surah, ayah, Arabic, translation) | 809 / 809 consistent |
| Verified span occurs in the couplet | 809 / 809 |
| Couplet matches the Ganjoor snapshot | 809 / 809 (similarity ≥ 0.85) |

These checks show the data matches its source editions, not that the editions are right. They found one source defect:

> **Basmala defect (59 citations, 23 distinct ayahs).** The cached Uthmani edition prefixes ayah 1 of every surah except al-Fatiha and at-Tawba with «بِسْمِ ٱللَّهِ ٱلرَّحْمَٰنِ ٱلرَّحِيمِ». Fooladvand's translation of the same ayahs does not include it. So in all 59 citations of an ayah 1 (17:1 ×11, 54:1 ×12, 48:1 ×6, …), the Arabic quoted in `shams-citations.csv` and in the Ganjoor patch carried a Basmala that is not part of the ayah and is not translated. **Fixed**; see Corrections below.

### Citations (blind review)
| Verdict | Links |
|---|---|
| Confirmed (cited ayah picked, medium/high, unique) | **791** (792 after the 28:80 correction) |
| Confirmed, but an adjacent ayah fits equally | 9 |
| Weak (picked at low confidence only) | 8 (7 after the correction) |
| Not supported | 1 |

After my manual check against the ayah texts:

- **Wrong reference (verified): 4572:4, ghazal 1948.** «لا یُلَقّیها … إِلا الصّابِرون» is cited as 41:35 («وَمَا يُلَقَّىٰهَآ إِلَّا ٱلَّذِينَ صَبَرُوا۟»). The couplet's wording is verbatim **28:80** («وَلَا يُلَقَّىٰهَآ إِلَّا ٱلصَّٰبِرُونَ»).
- **Probably a better reference: 4970:11, ghazal 2346.** «چو گفته‌ست انصتو … رو تا آشیانه» is cited as 7:204. **46:29** fits better: the jinn say «أَنصِتُوا۟», then «وَلَّوْا۟ إِلَىٰ قَوْمِهِم», returning home.
- **Doubtful: 3131:8, ghazal 507 → 20:66.** «جنبش این جمله عصاها» may only be the beating sticks of people moved by God, not the sorcerers' staffs. The annotation pass also rated it weak.
- **Weak but defensible (7):**
  - 2775:10 → 12:50 (Joseph declining release)
  - 4746:2 → 6:99 («ینعه», one shared word)
  - 5297:6 → 89:28 («رضا و مرتضی»)
  - 5388:4 → 12:20 (Joseph in the slave market)
  - 3553:4 → 12:92
  - 5871:33 → 89:3 («طاق و جفت»)
  - 5879:42 → 11:41
- **Correct, but the couplet spans two ayahs (7):** 20:17–18, 105:3–4, 28:31–32, 70:3–4, 28:29–30 (×3), 5:114–115. Consider recording the second ayah.

### AI-written text
- **Glosses:** 45 issues in 37 links, all applied to the sidecar (`links.jsonl`, original in `links.prereview.jsonl`). Examples:
  - **Major (2956:11 → 12:31):** the Persian gloss misread who is called and what is sacrificed.
  - 74:1: shiʿār (inner) and dithār (outer) garment reversed.
  - 105:3: the rhinoceros, the elephant's foe, replaced by "the weak".
  - 2:261: "hundredfold" understates seven ears of a hundred grains.
  - 8 relation labels corrected, e.g. «عجل سمین» and «بلی/الست» are quotations, not allusions.
  - The rest are English and Persian glosses that did not match each other.
- **Relation labels:** they disagree with the blind reviewer's independent judgment in 68 links, mostly paraphrase versus allusion. That boundary is interpretive, so these are left as is and listed in `flagged.csv`.
- **Verse figures:** 4 removed because the ayah names no such figure: 93:1, 54:1, 80:1 (Muhammad) and 95:2 (Moses). 7:172 stays tagged *Adam*, since it names the children of Adam. Note that this one verse supplies most of the Adam count.
- **Persian labels (5 fixed):**
  - «رجعت» → «مرگ، رستاخیز و معاد». رجعت is a Shiʿi technical term for return to this world.
  - «هیچ» → «هیچ‌کدام»
  - «کرامت انسان» → «مقام انسان»
  - «ابلیس و شیطان» → «ابلیس / شیطان»
  - «دنیا» → «دنیادوستی»

## Corrections applied to the reviewed data (2026-11-27)
Both fixes were made at the source and regenerated through the pipeline, not hand-edited.
- **Basmala.** `quran_retrieval.strip_basmala` now removes the prefix when the Uthmani edition is loaded, in both `sources()` and `enrich_shams.ayah()`. The clean retrieval text is left as cached. `fix_shams_citations.py` rewrote the stored quotations and appended meanings:
  - 64 rows in `reviewed.csv`, 59 of them exported
  - 10 rows in `enriched.csv`
  - 16 rows in `citations.csv`
- **4572:4.** 41:35 → 28:80 (القَصَص), with Arabic, translation, source URL and appended meaning from the editions, and a `review_note`.
- **Regeneration.** `prepare_shams_pr.py` ran against a clean sparse checkout of `ganjoor/ganjoor-data` at `7d7beab`. The patch changed in exactly 60 `CoupletSummary` lines: 59 Basmala quotations and 1 reference.
- **Verification.** `verify_shams_pr.py` re-verified 809 / 809 edits against the corrected editions. The poem's AI annotations and both reviews were re-run, and the blind review picks 28:80 at high confidence.

## Second reading of the 17 non-confirmed links (2026-11-28)
`recheck_doubtful.py` → `recheck.jsonl`. This reading is not blind. Each link went to two judges independently: Claude Opus 5.5 at max effort and Claude Sonnet 5.5 at high. Each judge saw:
- the whole poem;
- the cited ayah, the ayahs the blind review preferred, and their neighbours, all labelled, with Fooladvand's translation;
- the blind reviewer's reason.

Each judge chose one ruling: keep, replace, keep and add a second ayah, or drop. Every call was answered by the model it was sent to, with no fallback.

| Outcome | Links |
|---|---|
| Both keep | 3483:8 → 28:30, 3516:9 → 5:114, 4513:11 → 28:32, 4970:11 → 7:204, 5297:6 → 89:28, 5388:4 → 12:20 |
| Both drop | 2775:10 → 12:50, 3131:8 → 20:66, 5871:33 → 89:3 |
| Both keep and add | 2747:11 → 20:17 + 20:18, 4572:2 → 70:4 + 70:3 |
| Disagree | 3076:18 → 28:30, 3222:4 → 28:30, 3553:4 → 12:92, 4397:7 → 105:3, 4746:2 → 6:99, 5879:42 → 11:41 |

On the six disagreements, Opus would:
- keep 3076:18, 3222:4, 3553:4 and 4746:2;
- add 105:4 to 4397:7;
- drop 5879:42.

Sonnet would:
- add 28:29 to 3076:18;
- replace 3222:4 with 28:29;
- drop 3553:4 and 4746:2;
- keep 4397:7 and 5879:42 as they are.

The agreed rulings are applied by `apply_recheck_fixes.py`, which is idempotent:
- **The 3 drops** become `verification_status` `none`. Their reference and quotation are cleared, the meaning returns to its original, and `review_note` keeps the old reference and the reason.
- **The 2 additions** go in a new `extra_references` column, and the appended meaning quotes every ayah in Quran order.

`prepare_shams_pr.py` regenerated the patch and `shams-citations.csv` against `ganjoor-data@7d7beab`: 806 edits in 608 files. `verify_shams_pr.py`, extended to check the extra ayahs against both editions, verified 806/806. The six disputed links are unchanged and left for a human.

## Limitations
- The reviewer is the same model family that wrote the annotations, though in a separate blind setup. Calibration shows it discriminates well, but it is not a human philologist. The 18 non-confirmed links and a sample of the confirmed ones deserve a scholar's eye.
- Correct candidates can only come from the cited ayah, its neighbours and lexical matches, plus the reviewer's own "outside" suggestion. A purely thematic citation of a distant ayah would be judged only against that set.
- Fooladvand's translation is taken as published. Its wording was not re-evaluated.

## Files
`deterministic.json` · `blind.jsonl` · `calib.jsonl` · `written.jsonl` · `verses.jsonl` · `labels.json` · `verdicts.json` (per-link verdict) · `flagged.csv` (112 rows for human review) · `summary.json` · `recheck.jsonl` (second reading)
