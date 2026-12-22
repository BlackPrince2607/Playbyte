# Production content operations awaiting approval

Read-only inspection of the production database on 22 December 2026. No production row, policy, or schema was changed.

Feed delivery in this release withholds scored cards that are rejected, require review, or have pending verification, and it withholds scored cards that do not have four options and one correct answer. That filter changes what the API returns. It does not change stored status.

The operations below change production data and need explicit approval before they are applied.

## 1. Hold for editorial review: 10 live scored cards with four options

These cards are `review_required` because independent evidence is missing. The updated feed excludes them from delivery. Intended operation: keep each row stored, and either add supporting evidence and record verification, or retire the card after review.

| ID | Language | Category | Options | Reason | Prompt | Marked answer |
| --- | --- | --- | ---: | --- | --- | --- |
| `25ea1146-90ed-4fd1-9459-04d650f60c85` | en | indian-foods | 4 | missing-evidence | What is the main ingredient in Samosas? | Potatoes |
| `ac7e75f9-e789-428f-98a3-d8323f94a23c` | en | indian-foods | 4 | missing-evidence | Who invented the famous dish, Tandoori Chicken? | Chef at Moti Mahal |
| `bd287e77-dd98-414f-b0f5-14c8480e519e` | en | indian-foods | 4 | missing-evidence | Which region is famous for its seafood cuisine? | Kerala |
| `464b2de0-3fd5-4f70-b053-59169e2957e4` | en | math-puzzles | 4 | missing-evidence | I have keys but no locks, I have space but no room. What am I? | A keyboard |
| `48e43a84-4750-4e21-acaa-bbf9a01e9e4b` | en | tv-serials | 4 | missing-evidence | Which actor played the lead role in 'Kahaani Ghar Ghar Kii'? | Sakshi Tanwar |
| `54c76897-36ca-42b0-bbf1-3e6a7ebd6016` | en | tv-serials | 4 | missing-evidence | Which show is famous for the dialogue 'Bade acche lagte hain'? | Bade Achhe Lagte Hain |
| `ccbd16a9-7cc4-484f-8ffc-62c8bc307250` | en | word-puzzles | 4 | missing-evidence | I speak without a mouth and hear without ears. What am I? | Echo |
| `f759be19-5bce-407e-8173-8e82c20a7f78` | en | word-puzzles | 4 | missing-evidence | What has one eye but cannot see? | A needle |
| `faee3503-194a-4d8e-b01e-4b19624587df` | en | word-puzzles | 4 | missing-evidence | What has keys but can't open locks? | Piano |
| `c0866884-6381-4f5d-bd6f-20eb332485d8` | hi | tv-serials | 4 | missing-evidence | किस अभिनेता ने 'कसौटी जिंदगी की' में अनुराग का किरदार निभाया है? | पार्थ समथान |

## 2. Retirement list: 41 rejected live scored cards

Intended operation: move each card through the existing lifecycle, `live → closed → retired`. Keep the rows and their responses. Do not delete them.

| ID | Language | Category | Options | Reason | Prompt | Marked answer |
| --- | --- | --- | ---: | --- | --- | --- |
| `0a9f85e0-f296-4621-97b2-48155c239ba2` | en | bollywood | 3 | ambiguous-question | Bookings opened on which day? This weekend's theatre release | Thursday |
| `0acc72d1-8a62-4819-96c7-9ab93b0ca0e4` | en | bollywood | 3 | generic-filler | A film you leave the house to see on a large shared screen is a… | Theatre screening |
| `14e8ab5b-eb4e-4325-91f1-f0b5e1527497` | en | bollywood | 3 | generic-filler | Playing a film you have already finished is a… | Rewatch |
| `5b64a7ab-1f0d-4cb0-957f-c232f01291b0` | en | cricket | 3 | incorrect-factual-claim | In the 1st T20I, which player scored 102 runs? | Shreyas Iyer |
| `1cdf7db8-ae16-4feb-9d72-c38cdde34103` | en | indian-foods | 4 | ambiguous-question | Which dish is known as the 'King of Indian curries'? | Butter Chicken |
| `43cfaa40-b488-4a32-a893-4ad7218b824d` | en | indian-foods | 4 | ambiguous-question | What is the origin of butter chicken? | Punjab |
| `44dd9019-0cc5-402b-844d-95e38eae8f61` | en | indian-foods | 4 | multiple-correct-answers | What is the primary ingredient in Khichdi? | Rice |
| `473660df-2c55-4a19-9f48-dc76f38d9a7b` | en | indian-foods | 4 | ambiguous-question | Butter Chicken originated in which city? | Delhi |
| `67eeebe6-c8a3-420f-b2f9-0a6d6555ebe6` | en | kpop | 4 | ambiguous-question | How many members does NCT have? | 23 |
| `f9614d65-118f-4d87-95f1-18729f90d867` | en | kpop | 4 | ambiguous-question | Which K-pop idol is known for his powerful dance skills: Taeyang or Yunho? | Yunho |
| `197a26f6-c4c9-42ad-bb8c-726b071745ac` | en | math-puzzles | 4 | multiple-correct-answers | What has legs but doesn’t walk? | Table |
| `31449122-7eda-4a18-ac93-1c9a80f7fe81` | en | math-puzzles | 4 | duplicate-options | If you add 10 to this number, you get 25. What is the number? | 15 |
| `5e57f11b-6d44-44a1-baa6-57560ba2d80b` | en | math-puzzles | 4 | incorrect-answer | If you subtract ₹40 from ₹150, what do you get? | ₹100 |
| `787daa90-f2db-451b-aa68-5ea21c01e648` | en | math-puzzles | 4 | ambiguous-question | If you have 3 apples and you take away 2, how many do you have? | 2 |
| `bb12ed2a-2557-42e4-80af-7c3935844d24` | en | math-puzzles | 4 | duplicate-options | What is 200 divided by 25? | 8 |
| `c1c45c7f-a383-4994-be13-13d3c57cb764` | en | math-puzzles | 4 | ambiguous-question | What is the odd one out: 8, 27, 64, 125? | 27 |
| `660c78e7-2571-458d-9eb8-71c5d1693ed0` | en | maths | 4 | ambiguous-question | In a 3:2 ratio, how many parts do you have if there are 15 total parts? | 9 |
| `25828548-efb3-443f-a4a3-85edc59a7e87` | en | mythology | 4 | ambiguous-question | What is the main lesson from the story of the Mahabharata? | The importance of duty (dharma) |
| `c38b2dd3-eeeb-4803-9af3-e391f17a638f` | en | mythology | 4 | ambiguous-question | Which character is known for his unwavering dedication to his friend? | Karna |
| `69457262-f091-4963-9624-b1d5e397634c` | en | tv-serials | 3 | generic-filler | An episode that reveals a major secret is often called a… | Twist episode |
| `bc8e396f-ddca-40cf-bb29-91d677490791` | en | tv-serials | 4 | incorrect-factual-claim | Which show featured the character 'Karan Singh Grover'? | Dil Mil Gaye |
| `e42497de-dbc1-4496-b421-22e087ff0b84` | en | tv-serials | 3 | generic-filler | A long-running daily Indian family drama is often called a… | Soap / serial |
| `f30d43d1-a109-4481-9319-b04dcb868c22` | en | tv-serials | 3 | generic-filler | The main romantic pair of a serial are usually called the… | Lead pair |
| `4f99701b-e6ea-48bc-8d93-9c030895fe10` | en | word-puzzles | 4 | multiple-correct-answers | What has a neck but no head? | Bottle |
| `592475ca-d120-4bea-8647-66f43c0c2b2b` | en | word-puzzles | 4 | broken-puzzle | Unscramble these letters to make a sweet treat: RICEK | Ice Cream |
| `895313a0-2eac-4f38-8f9a-e77ab48dd051` | en | word-puzzles | 4 | ambiguous-question | What has four wheels and flies? | A garbage truck |
| `ae389a5f-4f14-4e80-bc93-02634de00064` | en | word-puzzles | 4 | multiple-solutions | Rearrange this word to make something we use daily: TBLEA | Table |
| `d766c987-0e79-4e3d-8a54-b280ca1590be` | en | word-puzzles | 4 | broken-puzzle | Unscramble these letters to make a vehicle: RCAI | Car |
| `11060213-c19a-4fed-be1d-841a6f6ba152` | hi | bollywood | 3 | ambiguous-question | किस गाने ने फ़िल्मफेयर अवार्ड जीता था? | टुम ही हो |
| `1e0e13c0-521e-449f-a584-5c1d48cac38c` | hi | bollywood | 4 | unsupported-dialogue | 'तु ही नहीं, मैं भी' ये डायलॉग किस फिल्म का है? | जुड़वा |
| `22dd6fab-4ee2-4c5b-abef-ebfcd4bc7b43` | hi | bollywood | 4 | ambiguous-question | किस फिल्म में नायक का नाम 'राज' है? | दिलवाले दुल्हनिया ले जाएंगे |
| `369733c7-1eec-48ec-af13-e3202cdbf62b` | hi | bollywood | 4 | ambiguous-question | कौन सी फिल्म में 'दिलवाले दुल्हनिया ले जाएंगे' का प्रसिद्ध डायलॉग है? | दिलवाले दुल्हनिया ले जाएंगे |
| `bb648baa-a63a-400b-a208-bc1b02558a90` | hi | bollywood | 3 | incorrect-factual-claim | किस फिल्म ने सबसे ज्यादा बॉक्स ऑफिस कलेक्शन किया था? | बाहुबली |
| `c9323400-6dc4-448a-b8ef-cee2a8cd7def` | hi | cricket | 4 | incorrect-factual-claim | इस मैच में सबसे ज्यादा रन किसने बनाए? | श्रेयरस अय्यर |
| `c1e9d238-11d6-4a52-b047-c73d0c1dfbd6` | hi | football | 4 | incorrect-factual-claim | फुटबॉल में सबसे तेज़ गोल कौन सा है? | मैथियस ब्लेज़क |
| `0aed3cd2-85e0-4e70-aeab-2d3433a36739` | hi | tv-serials | 4 | unsupported-dialogue | कौन से सीरियल में ये डायलॉग है, 'मैं तुम्हारे बिना नहीं रह सकता'? | कसौटी जिंदगी की |
| `4a97a42f-abce-4b4f-91b9-483f395a6db1` | hi | tv-serials | 4 | ambiguous-question | कौन सा लोकप्रिय टीवी शो सबसे पहले 2001 में ऑन एयर हुआ था? | कसौटी जिंदगी की |
| `4eb5a701-defb-47eb-828f-0a539d7c5b41` | hi | tv-serials | 4 | multiple-correct-answers | कौन सा सीरियल बहू बनकर सास का दिल जीतने के लिए मशहूर है? | ससुराल सिमर का |
| `6d39433a-209c-4de5-b792-f867e3cbf69e` | hi | tv-serials | 4 | ambiguous-question | किस विदेशी सीरियल के भारतीय रूपांतरण में सास-बहू की कहानी है? | कसौटी जिंदगी की |
| `a9d50907-3af7-4262-8a55-085150540884` | hi | tv-serials | 4 | unsupported-dialogue | किस सीरियल में 'बैंक बैलेंस बड़ा' का डायलॉग है? | कसौटी जिंदगी की |
| `c05a6343-ce71-4778-a76c-01ce408c0ca1` | hi | tv-serials | 4 | multiple-correct-answers | कौन सा सीरियल सास-बहू ड्रामा पर आधारित है? | कसौटी जिंदगी की |

## 3. Review required and already hidden by the three-option rule: 11 live scored cards

Intended operation: retire, or rewrite with four options and supporting evidence. Rewriting published cards that have responses is not proposed.

| ID | Language | Category | Options | Reason | Prompt | Marked answer |
| --- | --- | --- | ---: | --- | --- | --- |
| `5f4c9107-d273-4b12-8188-4699142032fe` | en | cricket | 3 | missing-evidence | The fielding side is limited in how many fielders can be outside the circle at the start of a T20. W | The powerplay |
| `58568251-2780-4ff5-8776-75d7baf080de` | en | football | 3 | missing-evidence | Two local clubs play each other and the city splits. What is that match called? | A derby |
| `a74850be-28d2-42a1-934d-8d52fd792916` | en | football | 3 | missing-evidence | A sport uses a round ball and a goal, and outfield players may not handle the ball. Which sport is i | Football |
| `13f0e2a3-028b-4706-bdfb-1227f382d799` | en | kpop | 3 | missing-evidence | You know every fan chant and the colour of the official light. Which concert habit is that? | Lightstick up — you know every fan chant |
| `31f28222-2462-4407-b22a-e979651e9823` | en | kpop | 3 | missing-evidence | Translated lines on screen while you hear the original actors are… | Subtitles |
| `c0319dc6-5562-413e-9408-bbd29f61152b` | en | kpop | 3 | missing-evidence | You skip the promoted single and loop the deep cuts. Which playlist habit is that? | B-sides — the songs they skip promoting |
| `2fc2b32c-84e5-4113-9a68-6f37d5c5374c` | en | math-puzzles | 3 | missing-evidence | If all A are B, and this is A, then it is… | Definitely B |
| `58cf51ea-65ae-442a-b12d-77f7a318ca2f` | en | word-puzzles | 3 | missing-evidence | I have keys but no locks, space but no room. What am I? | A keyboard |
| `fa58b793-8a6e-4a12-90a9-8860066e869d` | en | word-puzzles | 3 | missing-evidence | What has cities but no houses, and roads but no cars? | A map |
| `51d446af-1670-4c99-8c7c-d2c38016b8e2` | hi | bollywood | 3 | missing-evidence | किस गाने में 'साकी साकी' शब्द का इस्तेमाल हुआ है? | साकी साकी |
| `9d67b694-0dff-47ff-9ee8-c0a48f7977fa` | hi | bollywood | 3 | missing-evidence | किस अभिनेता ने 'कभी खुशी कभी ग़म' में 'रोमैंटिक' का किरदार निभाया था? | शाहरुख़ ख़ान |

## 4. Verified but hidden by the three-option rule: 15 live scored cards

Intended operation: editorial decision to add a fourth distinct option on a replacement card, or retire. Do not change options on cards that already have responses.

| ID | Language | Category | Options | Reason | Prompt | Marked answer |
| --- | --- | --- | ---: | --- | --- | --- |
| `aee0f6b8-5618-4089-8f03-de5b6593370d` | en | cricket | 3 | verified | What is the maximum number of overs a bowler can bowl in a T20 match? | 4 |
| `b6da790f-699a-4299-bc75-d9f9208f2cb4` | en | cricket | 3 | verified | Which player was the Player of the Match in the 1st T20I against New Zealand? | Sanju Samson |
| `f759bcce-8fab-4820-acba-6a25487fc7d7` | en | cricket | 3 | verified | A batter scores a hundred runs in one innings. What is that score called? | A century |
| `a926f835-6edf-46b7-9c68-5dbf3e5f41e9` | en | math-puzzles | 3 | verified | A shirt costs ₹800. 25% off is… | ₹600 |
| `04390aad-4da6-4bf6-a18a-1507fb94d023` | en | maths | 3 | verified | 12 + 8 − 5 equals… | 15 |
| `1571b446-ad00-46be-8b55-167629851c9e` | en | maths | 3 | verified | A 2:1 mix of water to milk. For 2 cups milk you need… | 4 cups water |
| `83cec7da-0ad0-4954-9441-2ac69728c7e1` | en | maths | 3 | verified | The next even number after 8 is… | 10 |
| `f6a0b3ba-eeff-4331-a385-4d6ec702871f` | en | maths | 3 | verified | Half of 100 is… | 50 |
| `43ca6496-3922-44a7-8c64-013755be26c3` | en | word-puzzles | 3 | verified | Unscramble these letters to make a fruit: PLEAP | Apple |
| `51d4f165-609c-4fb9-a1aa-cb98ad2af285` | en | word-puzzles | 3 | verified | Which word means almost the same as 'happy'? | Glad |
| `7391dd98-094d-4009-995d-6fdd90e0b5f9` | en | word-puzzles | 3 | verified | Complete the word: T_G_R | Tiger |
| `c0bb8440-a98f-490a-bd09-75620633b66b` | en | word-puzzles | 3 | verified | Fill in the blanks: C_FF__ | Coffee |
| `158e5828-b279-47f7-8489-893f936f38d5` | hi | bollywood | 3 | verified | किस अभिनेता ने 'बाजीराव मस्तानी' में मुख्य भूमिका निभाई थी? | रणवीर सिंह |
| `7a83c514-4246-4ee3-add1-3baa3c4a0c4b` | hi | bollywood | 3 | verified | 'तुम ही हो' गाना किस फिल्म का है? | आशिकी 2 |
| `e0690f7b-4734-4f3f-9d5d-9f1cfa98bb93` | hi | bollywood | 3 | verified | किस फिल्म में शाहरुख़ ख़ान ने 'राज' का किरदार निभाया था? | दिलवाले दुल्हनिया ले जाएंगे |

## 5. Draft and ready scored cards that are not verified

Transition checks block these from becoming live until verification passes.

| ID | Language | Category | Options | Reason | Prompt | Marked answer |
| --- | --- | --- | ---: | --- | --- | --- |
| `fae18cf1-8c3a-4a5a-8f46-1d6aeaffbee0` | en | boys-girls | 3 | missing-evidence | Who directed the movie Gangubai Kathiawadi? | Sanjay Leela Bhansali |
| `1a068676-f0dc-4559-a7ee-a46c2e4d7388` | en | general-knowledge | 3 | missing-evidence | What is the most popular home remedy for cold in India? | Turmeric milk |
| `efe6e5b9-b156-422d-8801-7f6be6f797ab` | en | general-knowledge | 4 | missing-evidence | Which dish is traditionally made during Diwali celebrations? | Gulab Jamun |
| `90796cef-650c-4dc4-9274-f00542f43698` | en | kpop | 3 | missing-evidence | You know every fan chant and the colour of the official light. Which concert habit is that? | Lightstick up — you know every fan chant |
| `8c9fb654-a35f-4f8c-97df-7f42d9a781a4` | en | tv-serials | 3 | missing-evidence | Who played the role of 'Karan' in 'Kahaani Ghar Ghar Kii'? | Kiran Karmarkar |

## 6. Stored emoji-football items with ambiguous Ronaldo alternatives

Production still stores the shared alternative. The bundled English and Hindi packs contain the corrected alternatives. Remote pack delivery excludes these four stored items while their alternatives remain ambiguous.

Intended operation, after approval: import the corrected bundled emoji-football packs so these stored rows receive the corrected alternatives.

| ID | Locale | Answer | Stored alternatives | Verification |
| --- | --- | --- | --- | --- |
| `ef.ronaldo.hi` | hi-IN | क्रिस्टियानो रोनाल्डो | रोनाल्डो, CR7 | review_required: ambiguous-alias |
| `ef.r9.hi` | hi-IN | रोनाल्डो नाज़ारियो | रोनाल्डो, R9 | review_required: ambiguous-alias |
| `ef.ronaldo` | en-IN | Cristiano Ronaldo | Ronaldo, CR7 | review_required: ambiguous-alias |
| `ef.r9` | en-IN | Ronaldo Nazário | Ronaldo, R9, Brazilian Ronaldo | review_required: ambiguous-alias |

## 7. Inventory policy

Stored `content_category_policies` rows are still minimum 6, target 12, and maximum 24. The proposed values are minimum 12, target 24, and maximum 48. Changing them increases generation volume and needs separate approval.

## 8. Schema migration required before backend deployment

Production `user_streaks` has these columns: `user_id`, `current_count`, `best_count`, `last_active_date`, `freezes`, `milestones`, `updated_at`.

The backend in this release reads and writes `user_streaks.lost_count` and `user_streaks.lost_on`. Migration `supabase/migrations/0023_streak_repair.sql` adds those two columns and a nonnegative check. It is additive. It has not been applied.

Migrations 0018 through 0022 correspond to tables and columns that are present in production: `moment_views`, `moments.prompt_video_url`, content intelligence tables, inventory policy columns, `moments.quality_details`, and editorial CMS tables.

Apply 0023 before deploying this backend, and only with approval.
