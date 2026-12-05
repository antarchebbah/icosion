# Ingestion Pipeline Build Summary

**Date:** 2026-08-02T18:36:33.886763Z
**Input File:** `algiers_quizzes1.json`
**Output Database:** `questions.db`
**Database SHA-256:** `5ae16284282531a0b81a304fc72f4ef52b881dd8883e80c07d57437557f9d4f2`
**Explanation Profile:** `without-all-explanation`
**Build Status:** PASSED

## Ingestion Metrics

| Metric | Count |
| :--- | :--- |
| Source Rows | 64650 |
| Duplicate Rows (Skipped) | 7752 |
| Quarantined Critical Rows (Skipped) | 179 |
| Questions Imported | 56719 |
| Categories Created | 49 |
| Subcategories Created | 1085 |
| Options Created | 257986 |
| Clinical Cases | 2270 |
| SAQ / QROC Accepted-Answer Rows | 0 |
| Tags Linked | 142161 |
| Exam Occurrences | 61417 |
| Media Rows | 292 |

## Audit Gate

| Severity | Count |
| :--- | :--- |
| Critical errors | 0 |
| Audit warnings | 1 |

## Source Data Handling

Observations and deterministic transformations are not counted as warnings. Quarantined rows are excluded because they cannot be graded safely without inventing medical content.

### Informational Observations

| Category | Count |
| :--- | :--- |
| Duplicate source memberships deduplicated | 7752 |
| Clinical cases lacking one or more response formats | 2270 |
| Multi-source durable questions | 70 |

<details>
<summary>Representative samples</summary>

* **Duplicate source memberships deduplicated:** Row 6065 (ID: 303713)
* **Duplicate source memberships deduplicated:** Row 6066 (ID: 303712)
* **Duplicate source memberships deduplicated:** Row 6067 (ID: 303711)
* **Duplicate source memberships deduplicated:** Row 6068 (ID: 303710)
* **Duplicate source memberships deduplicated:** Row 6069 (ID: 303709)
* **Multi-source durable questions:** Row 11108 (ID: 15428)
* **Multi-source durable questions:** Row 11115 (ID: 15421)
* **Multi-source durable questions:** Row 11152 (ID: 15384)
* **Multi-source durable questions:** Row 19121 (ID: 2712)
* **Multi-source durable questions:** Row 19124 (ID: 2709)

</details>

### Deterministic Transformations

| Category | Count |
| :--- | :--- |
| Question HTML converted to structured text | 1066 |
| SCQ with multiple answer keys reclassified as MCQ | 25 |
| Non-SAQ accepted-answer metadata ignored | 2 |
| Valid category-level content mapped to General subcategory | 2 |
| Question latest year aligned to normalized occurrences | 1 |

<details>
<summary>Representative samples</summary>

* **Question HTML converted to structured text:** Row 95 (ID: 54864)
* **Question HTML converted to structured text:** Row 105 (ID: 54267)
* **Question HTML converted to structured text:** Row 118 (ID: 54236)
* **Question HTML converted to structured text:** Row 122 (ID: 54040)
* **Question HTML converted to structured text:** Row 148 (ID: 50971)
* **SCQ with multiple answer keys reclassified as MCQ:** Row 456 (ID: 11624)
* **SCQ with multiple answer keys reclassified as MCQ:** Row 1913 (ID: 26681)
* **SCQ with multiple answer keys reclassified as MCQ:** Row 2412 (ID: 26284)
* **SCQ with multiple answer keys reclassified as MCQ:** Row 9878 (ID: 49848)
* **SCQ with multiple answer keys reclassified as MCQ:** Row 9914 (ID: 17997)
* **Non-SAQ accepted-answer metadata ignored:** Row 2671 (ID: 25736)
* **Non-SAQ accepted-answer metadata ignored:** Row 61428 (ID: 34273)
* **Valid category-level content mapped to General subcategory:** Row 39867 (ID: 8538)
* **Valid category-level content mapped to General subcategory:** Row 52458 (ID: 277423)
* **Question latest year aligned to normalized occurrences:** Exam year: declared year replaced by newest normalized occurrence for 0459f608-732f-597a-93c2-684ea6fe69f5: 2026 -> 2025

</details>

### Quarantined Defects

| Category | Count |
| :--- | :--- |
| combination question with fewer than two choices | 32 |
| combination question without exactly one correct choice | 29 |
| clinical case cascade from invalid child (combination question without exactly one correct choice) | 26 |
| MCQ without any correct option | 19 |
| clinical case cascade from invalid child (MCQ without any correct option) | 13 |
| clinical case cascade from invalid child (duplicate option labels) | 13 |
| missing canonical exam source occurrence | 12 |
| clinical case declared question count mismatch (declared 10, found 9) | 9 |
| clinical case cascade from invalid child (combination question with fewer than two choices) | 6 |
| clinical case declared question count mismatch (declared 6, found 5) | 5 |
| clinical case cascade from invalid child (empty question text) | 4 |
| duplicate option labels | 3 |
| choice question with fewer than two options | 2 |
| empty question text | 2 |
| clinical case cascade from invalid child (missing canonical exam source occurrence) | 2 |
| clinical case declared question count mismatch (declared 5, found 2) | 2 |

<details>
<summary>Representative samples</summary>

* **MCQ without any correct option:** Row 61 (ID: 130148)
* **MCQ without any correct option:** Row 1059 (ID: 130150)
* **MCQ without any correct option:** Row 2567 (ID: 25546)
* **MCQ without any correct option:** Row 9782 (ID: 175949)
* **MCQ without any correct option:** Row 12320 (ID: 9255)
* **clinical case cascade from invalid child (MCQ without any correct option):** Row 2568 (ID: 25545)
* **clinical case cascade from invalid child (MCQ without any correct option):** Row 2569 (ID: 25544)
* **clinical case cascade from invalid child (MCQ without any correct option):** Row 18392 (ID: 32151)
* **clinical case cascade from invalid child (MCQ without any correct option):** Row 18393 (ID: 32150)
* **clinical case cascade from invalid child (MCQ without any correct option):** Row 18395 (ID: 32148)
* **choice question with fewer than two options:** Row 3568 (ID: 50883)
* **choice question with fewer than two options:** Row 9771 (ID: 175960)
* **combination question with fewer than two choices:** Row 4633 (ID: 36184)
* **combination question with fewer than two choices:** Row 6321 (ID: 31656)
* **combination question with fewer than two choices:** Row 6530 (ID: 31609)
* **combination question with fewer than two choices:** Row 6850 (ID: 29618)
* **combination question with fewer than two choices:** Row 7669 (ID: 24706)
* **combination question without exactly one correct choice:** Row 9066 (ID: 49563)
* **combination question without exactly one correct choice:** Row 9281 (ID: 5012)
* **combination question without exactly one correct choice:** Row 9793 (ID: 54922)
* **combination question without exactly one correct choice:** Row 9939 (ID: 17945)
* **combination question without exactly one correct choice:** Row 10478 (ID: 16780)
* **clinical case cascade from invalid child (duplicate option labels):** Row 9576 (ID: 52951)
* **clinical case cascade from invalid child (duplicate option labels):** Row 9577 (ID: 52950)
* **clinical case cascade from invalid child (duplicate option labels):** Row 9578 (ID: 52949)
* **clinical case cascade from invalid child (duplicate option labels):** Row 9579 (ID: 52948)
* **clinical case cascade from invalid child (duplicate option labels):** Row 9580 (ID: 52947)
* **duplicate option labels:** Row 9581 (ID: 52946)
* **duplicate option labels:** Row 20229 (ID: 52643)
* **duplicate option labels:** Row 37153 (ID: 53949)
* **clinical case cascade from invalid child (combination question without exactly one correct choice):** Row 10476 (ID: 16782)
* **clinical case cascade from invalid child (combination question without exactly one correct choice):** Row 10477 (ID: 16781)
* **clinical case cascade from invalid child (combination question without exactly one correct choice):** Row 10479 (ID: 16779)
* **clinical case cascade from invalid child (combination question without exactly one correct choice):** Row 10480 (ID: 16778)
* **clinical case cascade from invalid child (combination question without exactly one correct choice):** Row 10481 (ID: 16777)
* **empty question text:** Row 10664 (ID: 48175)
* **empty question text:** Row 18754 (ID: 48473)
* **missing canonical exam source occurrence:** Row 11050 (ID: 53240)
* **missing canonical exam source occurrence:** Row 18826 (ID: 214938)
* **missing canonical exam source occurrence:** Row 18827 (ID: 214937)
* **missing canonical exam source occurrence:** Row 18828 (ID: 214936)
* **missing canonical exam source occurrence:** Row 18829 (ID: 214935)
* **clinical case declared question count mismatch (declared 6, found 5):** Row 16412 (ID: 6)
* **clinical case declared question count mismatch (declared 6, found 5):** Row 16413 (ID: 5)
* **clinical case declared question count mismatch (declared 6, found 5):** Row 16414 (ID: 4)
* **clinical case declared question count mismatch (declared 6, found 5):** Row 16415 (ID: 3)
* **clinical case declared question count mismatch (declared 6, found 5):** Row 16416 (ID: 2)
* **clinical case cascade from invalid child (empty question text):** Row 18755 (ID: 48472)
* **clinical case cascade from invalid child (empty question text):** Row 18756 (ID: 48471)
* **clinical case cascade from invalid child (empty question text):** Row 18757 (ID: 48470)
* **clinical case cascade from invalid child (empty question text):** Row 18758 (ID: 48469)
* **clinical case cascade from invalid child (missing canonical exam source occurrence):** Row 33407 (ID: 56728)
* **clinical case cascade from invalid child (missing canonical exam source occurrence):** Row 33408 (ID: 56729)
* **clinical case declared question count mismatch (declared 5, found 2):** Row 37331 (ID: 218249)
* **clinical case declared question count mismatch (declared 5, found 2):** Row 37332 (ID: 218251)
* **clinical case declared question count mismatch (declared 10, found 9):** Row 38920 (ID: 30868)
* **clinical case declared question count mismatch (declared 10, found 9):** Row 38921 (ID: 30867)
* **clinical case declared question count mismatch (declared 10, found 9):** Row 38922 (ID: 30866)
* **clinical case declared question count mismatch (declared 10, found 9):** Row 38923 (ID: 30865)
* **clinical case declared question count mismatch (declared 10, found 9):** Row 38924 (ID: 30863)
* **clinical case cascade from invalid child (combination question with fewer than two choices):** Row 51830 (ID: 44344)
* **clinical case cascade from invalid child (combination question with fewer than two choices):** Row 51831 (ID: 44343)
* **clinical case cascade from invalid child (combination question with fewer than two choices):** Row 51832 (ID: 44342)
* **clinical case cascade from invalid child (combination question with fewer than two choices):** Row 51833 (ID: 44341)
* **clinical case cascade from invalid child (combination question with fewer than two choices):** Row 51834 (ID: 44340)

</details>

## Breakdown by Question Type

| Type | Count |
| :--- | :--- |
| combination | 7066 |
| mcq | 5393 |
| saq | 4658 |
| scq | 39602 |

## Breakdown by Exam Source

| Source | Count |
| :--- | :--- |
| Externat Alger | 51201 |
| Résidanat Alger | 5588 |

## Builder Filter Readiness

| Metric | Count |
| :--- | :--- |
| Missing exam source | 0 |
| Missing year | 1304 |
| Standalone questions | 44696 |
| Clinical case questions | 12023 |
| Questions with multiple exam years | 2447 |
| Self-graded QROC questions | 4658 |
| Occurrences with invalid years | 3 |

## Breakdown by Year Range

| Year range | Count |
| :--- | :--- |
| 2020-2029 | 31268 |
| 2010-2019 | 15914 |
| 2000-2009 | 7886 |
| 1990-1999 | 347 |
| Missing year | 1304 |

## Breakdown by Category

| Category | Count |
| :--- | :--- |
| Hépato-Gastro-Entérologie | 4029 |
| Endocrinologie | 3281 |
| MPR Ortho Rhumato | 3218 |
| Cardiologie | 3143 |
| Neurologie | 2587 |
| Pédiatrie | 2524 |
| Pneumologie | 2511 |
| Gynécologie et Obstétrique | 2397 |
| Anapathologie | 2342 |
| O.R.L. | 2201 |
| Hématologie | 1831 |
| Histologie (2ème année) | 1800 |
| Physiologie (2ème année) | 1709 |
| Epidémiologie | 1429 |
| Maladies infectieuses | 1405 |
| Ophtalmologie | 1331 |
| Pharmacologie | 1226 |
| Anatomie (2ème année) | 1219 |
| Médecine de travail | 1033 |
| Microbiologie | 950 |
| Urologie | 876 |
| Immunologie clinique | 832 |
| U.M.C. | 823 |
| Cytologie | 791 |
| Génétique | 789 |
| Radiologie | 748 |
| Biochimie (2ème) | 737 |
| Psychiatrie | 736 |
| Immunologie fondamentale | 725 |
| Biochimie (1ère année) | 660 |
| Biochimie (3ème) | 638 |
| Gériatrie | 631 |
| Anatomie (1ère année) | 603 |
| Maladies de système | 514 |
| Parasitologie | 499 |
| Dermatologie | 486 |
| Sémiologie | 477 |
| Embryologie | 473 |
| Histologie (1ère année) | 473 |
| Physiologie (1ère année) | 410 |
| Physiopathologie | 298 |
| Néphrologie | 251 |
| Oncologie médicale | 232 |
| Médecine Légale | 225 |
| Biophysique (2ème) | 176 |
| Droit médical | 162 |
| Economie de la santé | 129 |
| Psychologie Médicale | 129 |
| Biostatistique | 30 |

## Actionable Validation Warnings

Total warnings: **23**

| Category | Count |
| :--- | :--- |
| Question text quality | 23 |

<details>
<summary>Click to view warning samples</summary>

* Row 18824 (ID: 0aefc6a8-72b8-543c-9ab9-e6d53126e5e8): Extremely short question text (length: 4).
* Row 18837 (ID: ed8a3728-1dff-5167-9d1e-e566d35ce1c9): Extremely short question text (length: 4).
* Row 18849 (ID: 00bf70f7-1917-5867-8c87-aab43c4fe821): Extremely short question text (length: 4).
* Row 18852 (ID: 1405bd9a-cb2b-5bc5-8f3a-14f9e9600b95): Extremely short question text (length: 4).
* Row 18853 (ID: 4011d9f6-f1a7-5db0-8949-c16918a5ed13): Extremely short question text (length: 4).
* Row 18854 (ID: 9f3ec17e-e6ce-5860-83d2-5d007839895a): Extremely short question text (length: 4).
* Row 18855 (ID: 9604c2ae-8e60-5662-ab63-166c62c654e7): Extremely short question text (length: 4).
* Row 18856 (ID: 0234b1ab-9601-5b45-a736-3540ef194c8e): Extremely short question text (length: 4).
* Row 18857 (ID: abd652ae-3d04-56e9-8048-58840e39632d): Extremely short question text (length: 4).
* Row 20461 (ID: bfc32db5-32b4-5550-9ec6-490b7a5e4893): Extremely short question text (length: 4).
* Row 20462 (ID: 28ba853a-5938-5ac9-bd08-6c3c6474ec8b): Extremely short question text (length: 4).
* Row 20464 (ID: ea096894-6fce-5d5d-9804-0a4ff0118cc2): Extremely short question text (length: 4).
* Row 20465 (ID: be13b625-b3f4-56e4-853d-bd2dfd8ad24e): Extremely short question text (length: 4).
* Row 20471 (ID: 53de9918-c444-55df-a7a1-6ca43e9b3de8): Extremely short question text (length: 4).
* Row 20472 (ID: d986a847-9561-51ee-a93b-d5e74f399722): Extremely short question text (length: 4).
* Row 20818 (ID: 176d954a-30b3-5976-a5ad-10fbabcbf5c0): Extremely short question text (length: 4).
* Row 20829 (ID: dea58989-9599-5b04-ac33-25c1254ad544): Extremely short question text (length: 4).
* Row 20831 (ID: 1bb9cd97-50fc-5cbc-b2ac-dce45ccfdce3): Extremely short question text (length: 4).
* Row 20903 (ID: f7de134e-ba3a-5593-85e0-b6b30d775dbd): Extremely short question text (length: 4).
* Row 20904 (ID: a14da1d7-692a-500c-a162-d07f64099e12): Extremely short question text (length: 4).
* Row 20906 (ID: d37841e0-2467-501a-bc08-001846e59698): Extremely short question text (length: 4).
* Row 20907 (ID: bf99373d-b7d4-50f0-8cee-fae8d38dd348): Extremely short question text (length: 4).
* Row 21071 (ID: 54727e4a-ede0-5103-8d0a-9accb5d99227): Extremely short question text (length: 4).

</details>

## Audit Warnings

* Exam occurrences retained for manual review: 3