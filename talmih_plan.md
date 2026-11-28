# Quran references through Ganjoor's تلمیح annotations

Record a Quranic allusion on the words that carry it. Readers can find the reference in the poem's «آرایه‌های ادبی» tab or the individual couplet panel. The contribution goes through Ganjoor's suggestion and moderation workflow. The existing couplet meaning needs no edit. [Ganjoor's editor guide](https://blog.ganjoor.net/1405/07/25/literary-devices/)

## 1. Submit one example manually

Use **غزل شمارهٔ ۱۰۰۲ شمس، بیت ۸** (poem ID `3626`). Its second hemistich reads «پر شد و بشکافت که هل من مزید». The final three words echo the question spoken by Hell in Quran 50:30. The approved-tags endpoint returned an empty list on the initial check. Check again before submitting. [Poem](https://ganjoor.net/moulavi/shams/ghazalsh/sh1002) · [Quran 50:30](https://quran.com/50/30) · [Approved tags for this poem](https://api.ganjoor.net/api/ganjoor/literary/poem/3626/tags)

Sign in, open the poem editor, and find «آرایه‌های ادبی (پیشنهادی)». Select بیت ۸ and enter the following proposal.

| Field | Pilot entry |
| --- | --- |
| آرایه | تلمیح |
| عبارت | Select «هل من مزید» in the second hemistich |
| موضوع اشاره | قرآن، ق ۵۰:۳۰ |
| یادداشت پیشنهادی | عبارت «هل من مزید» پاسخ دوزخ در آیهٔ ۳۰ سورهٔ ق است. |

Look for an existing concept for the same verse before proposing a new one. Add the annotation and save the poem correction. The label «قرآن، ق ۵۰:۳۰» is a proposal. Existing approved examples use both quotations and story names. [Ganjoor's editor guide](https://blog.ganjoor.net/1405/07/25/literary-devices/) · [Approved تلمیح examples](https://api.ganjoor.net/api/ganjoor/literary/stats/tags?deviceId=10)

**Resume here after moderation.** Record the outcome, the final concept label, and any moderator feedback. If approved, check how the phrase and referent appear on the poem page. Use that convention for the local preview. If the moderator requests a change, revise the example before preparing submissions at scale.

## 2. Generate a local preview from the existing review file

Read [reviewed.csv](pilot-output/citations/shams/reviewed.csv) and select `verification_status == "supported"`. At plan creation this yields **865 candidates across 650 poems**. Reuse `poem_id`, `couplet_index`, `hemistichs`, `verified_span`, and `reference`. The saved Arabic and Fooladvand translation are evidence for review. This conversion requires no new OpenAI run.

For each candidate, locate the shortest distinctive phrase in the live poem. The saved span for the pilot covers the entire second hemistich, but the allusion occupies only «هل من مزید». Record the poem URL, couplet index, hemistich number, inclusive word range, selected words, Quran reference, proposed concept, and a short Persian note. Set aside ambiguous references, repeated phrases with uncertain positions, and spans that fail to match the live text.

## 3. Convert reviewed rows to API suggestions

Use `https://api.ganjoor.net` as the base URL. [Swagger UI](https://api.ganjoor.net/) · [OpenAPI specification](https://api.ganjoor.net/swagger/v1/swagger.json)

| Operation | Endpoint | What to do |
| --- | --- | --- |
| Resolve the approved device | `GET /api/ganjoor/literary/devices` | Look up device key `talmih` and its required slots `expression` (عبارت) and `referent` (موضوع اشاره). The observed IDs were 10, 19, and 20 respectively. Resolve them at runtime. |
| Resolve the concept | `GET /api/ganjoor/literary/concepts?query=…` | Reuse an equivalent concept ID. Otherwise suggest a short concept name using the pilot convention. |
| Check approved tags | `GET /api/ganjoor/literary/poem/{id}/tags` | Skip an equivalent annotation on the same span. Check by poem and position as well as concept, since a single verse can occur in several poems. |
| Check pending work | `GET /api/ganjoor/poem/correction/last/{id}` | This authenticated endpoint returns the submitting user's last unreviewed correction for the poem. Set aside poems with pending work to avoid displacing an existing suggestion. |
| Submit for moderation | `POST /api/ganjoor/poem/correction` | Authenticate with the contributor's account. Group reviewed suggestions by `poemId` in `literaryTags`. Each suggestion carries `coupletIndex`, `deviceId`, and `partsJson`. Use `suggestionNote` for the evidence. |

**Position check.** Ganjoor's suggestion code uses zero-based couplet indexes and `-1` for the whole poem. The Swagger description of the correction model gives a conflicting convention. The pilot's expected values are `coupletIndex=7`, `misra=2`, `wordStart=6`, and `wordEnd=8`. Word positions are one-based and inclusive. Verify the selected words against the live hemistich before sending. [Ganjoor's suggestion implementation](https://github.com/ganjoor/GanjoorService/blob/cb745eb02cc1124afb95fca901723cec470147ce/RMuseum/Services/Implementation/GanjoorService-Partials/GanjoorService-OpenAI-LiteraryTags.cs)

**Payload check.** Encode the two slot values as a JSON array, then serialize that array to a string for `partsJson`. The expression part identifies the slot and word range. The referent part identifies its slot and supplies an existing `conceptId` or a `suggestedConceptName`. Inspect the local preview first. When submissions resume, start with a small group and record each outcome. If a submission times out, check pending and approved records before retrying. [API specification](https://api.ganjoor.net/swagger/v1/swagger.json)

## 4. Optional clickable verse link

The current تلمیح device exposes an expression and a referent. It has no dedicated external-URL field. A verse-specific concept already gives readers a compact citation. If Ganjoor wants one-click access to the Arabic and Persian translation, propose associating an approved concept with a structured `surah:ayah` reference and rendering «مشاهدهٔ آیه و ترجمه» wherever the concept appears. One mapping could serve every poem citing that verse. This feature can be considered independently of the annotation pilot. [Live device catalogue](https://api.ganjoor.net/api/ganjoor/literary/devices)
